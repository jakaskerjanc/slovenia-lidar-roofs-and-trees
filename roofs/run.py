"""Goes through the work: the buildings of each chunk, and the trees of each chunk, which are work of their own. Any number of these can run at once on the same data folder;
each piece is locked while one works on it. Other machines take another part of the work, or simply a copy of the results so far."""
import fcntl
import json
import multiprocessing
import shutil
import signal
import sys
import time
import traceback
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from . import build, roofer, share as shared, trees
from .get import sha256
from .places import DATA, FAILED, PLAN, RESULTS, TREES, WORK, chunk_corner, write_whole
from .plan import plan
from .scan import OLD, by_hand

LEAST_ROOM = 5e9  # bytes free on the disk
IN_A_ROW = 3
# Seconds for each MB of the scan, with one core. Buildings take longer, as Roofer is slow.
PACE, TREE_PACE = 0.55, 0.25


def work() -> dict[str, dict]:
    """All there is to do: E450N120 stands for the buildings of a chunk, E450N120-trees for its trees."""
    return plan()["chunks"] | trees.chunks()


def stamp(name: str, about: dict, version: str) -> dict:
    return trees.stamp(about) if name.endswith(TREES) else build.stamp(name, about, version)


def effort(name: str, about: dict) -> float:
    return about["download_MB"] * (TREE_PACE if name.endswith(TREES) else PACE)


@contextmanager
def lock(chunk: str):
    """Yields whether the chunk is ours. The system frees the lock when the process ends, however it ends."""
    folder = WORK / "locks"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / chunk).open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def result(chunk: str, results: Path | None = None) -> dict | None:
    f = (results or RESULTS) / chunk / "chunk.json"
    return json.loads(f.read_text()) if f.exists() else None


def part_of(chunks: dict, i: int, n: int) -> list[str]:
    """The i-th of n parts that take about equally long. It depends on the plan only, so every machine finds the same parts."""
    load, parts = [0] * n, [[] for _ in range(n)]
    for c in sorted(chunks, key=lambda c: (-effort(c, chunks[c]), c)):
        k = load.index(min(load))
        load[k] += effort(c, chunks[c]) + 1
        parts[k].append(c)
    return sorted(parts[i - 1], key=chunk_corner)


def choose(names: list[str], part: str | None, only: str | None = None) -> list[str]:
    chunks = {c: about for c, about in work().items() if not only or (only == "trees") == c.endswith(TREES)}
    if unknown := [n for n in names if n not in chunks]:
        raise SystemExit(f"Not in the plan: {', '.join(unknown)}")
    if part:
        try:
            i, n = map(int, part.split("/"))
        except ValueError:
            i = n = 0
        if not 1 <= i <= n:
            raise SystemExit("--part is written as 2/5: the second of five parts")
        inside = part_of(chunks, i, n)
        return [c for c in inside if not names or c in names]
    return names or list(chunks)


def to_do(names: list[str], again=False, better=False, results: Path | None = None) -> list[str]:
    """Chunks without a result. With `again` also those that are out of date, with `better` those for which a scan has come since."""
    chunks, version, out = work(), roofer.version(), []
    for c in names:
        r = result(c, results)
        if r is None or again and r["stamp"] != stamp(c, chunks[c], version) or better and improved(r):
            out.append(c)
    return out


def improved(r: dict) -> bool:
    sources = json.loads((PLAN / "scan.json").read_text())
    return any(by_hand(s) or sources.get(s, [OLD])[0] != OLD for s in r["old_scan"] + r["no_scan"])


def work_through(todo: list[str], jobs: int, share: Path | None = None):
    """Does the chunks one after another. With a share, results and reasons of failures go there too."""
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    chunks, version = work(), roofer.version()
    results, reasons = (share / "results", share / "failed") if share else (RESULTS, FAILED)
    if share:
        # What broke off an earlier try comes last, so that it does not keep the others from being done.
        todo = sorted(todo, key=lambda c: (reasons / f"{c}.txt").exists())
    before, failed, in_a_row = {c: result(c, results) for c in todo}, 0, 0
    for k, c in enumerate(todo, 1):
        with lock(c) as ours:
            # Another process may be on it, or have done it since the list was made.
            if not ours or result(c, results) != before[c]:
                continue
            if shutil.disk_usage(DATA).free < LEAST_ROOM:
                raise SystemExit(f"Less than {LEAST_ROOM / 1e9:.0f} GB free in {DATA}, so this stops here. What is done stays.")
            say = lambda text: print(f"{time.strftime('%H:%M:%S')} {c} {text}", flush=True)
            say(f"starting, {k} of {len(todo)}: {f"trees in {chunks[c]['squares']} squares" if c.endswith(TREES) else f"{chunks[c]['buildings']} buildings"}, about {chunks[c]['download_MB']} MB")
            try:
                if share:
                    # A machine that is killed cannot say so afterwards.
                    write_whole(reasons / f"{c}.txt", "Started and not ended: in work, or the machine was stopped or ran out of memory.\n")
                # A result that is only here could not be copied the last time.
                if not (share and before[c] is None and (r := result(c)) and r["stamp"] == stamp(c, chunks[c], version)):
                    if c.endswith(TREES):
                        trees.build(c, chunks[c], say)
                    else:
                        build.build(c, chunks[c], version, jobs, say)
                if share:
                    shared.put(RESULTS / c, results)
            except Exception:
                failed, in_a_row = failed + 1, in_a_row + 1
                write_whole(reasons / f"{c}.txt", traceback.format_exc())
                say(f"FAILED, see {reasons / c}.txt: {traceback.format_exc().splitlines()[-1][:300]}")
                if in_a_row == IN_A_ROW:
                    raise SystemExit(f"{IN_A_ROW} chunks in a row failed, so something is wrong here and this stops. What is done stays.")
            else:
                in_a_row = 0
                (reasons / f"{c}.txt").unlink(missing_ok=True)
    if failed:
        raise SystemExit(f"{failed} chunks failed. Run the same command again to try them once more.")


def run(todo: list[str], workers: int, jobs: int, share: Path | None = None):
    if workers == 1:
        return work_through(todo, jobs, share)
    group = [multiprocessing.get_context("spawn").Process(target=work_through, args=(todo, jobs, share)) for _ in range(workers)]
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        for p in group:
            p.start()
        for p in group:
            p.join()
    finally:
        for p in group:
            p.terminate()
    if any(p.exitcode for p in group):
        raise SystemExit(1)


def time_spent(spans: list[tuple[int, int]]) -> int:
    """Seconds in which at least one chunk was in work."""
    total = last = 0
    for began, ended in sorted(spans):
        total += max(0, ended - max(began, last))
        last = max(last, ended)
    return total


def status(names: list[str]):
    chunks, version = work(), roofer.version()
    done = {c: r for c in names if (r := result(c))}
    left = [c for c in names if c not in done]
    count, busy = Counter(), []
    ours = [r for c, r in done.items() if not c.endswith(TREES)]
    for r in ours:
        count.update(r["status"])
    for c in left:
        with lock(c) as free:
            if not free:
                busy.append(c)
    failed = [c for c in left if (FAILED / f"{c}.txt").exists() and c not in busy]
    old = [c for c, r in done.items() if r["stamp"] != stamp(c, chunks[c], version)]
    total, made = sum(chunks[c].get("buildings", 0) for c in names), sum(r["buildings"] for r in ours)
    planted = [c for c in names if c.endswith(TREES)]
    print(f"chunks     {len(ours)} of {len(names) - len(planted)} done with buildings, {len(done) - len(ours)} of {len(planted)} with trees; {len(busy)} in work, {len(failed)} failed")
    print(f"trees      {sum(r['trees'] for c, r in done.items() if c.endswith(TREES))}")
    print(f"buildings  {made} of {total}" + "".join(f"\n             {k}: {v}" for k, v in count.most_common()))
    print(f"to fetch   about {sum(chunks[c]['download_MB'] for c in left) / 1e3:.0f} GB")
    timed = {c: r for c, r in done.items() if "began" in r}
    if timed:
        # The download decides nearly everywhere, so time goes with it.
        pace = time_spent([(r["began"], r["ended"]) for r in timed.values()]) / max(sum(effort(c, chunks[c]) for c in timed), 1)
        hours = pace * sum(effort(c, chunks[c]) for c in left) / 3600
        print(f"time left  about {hours:.0f} hours at the pace so far")
    for title, some in (("in work", busy), ("failed", failed), ("out of date (run --again)", old), ("with a better scan now (run --better)", [c for c, r in done.items() if improved(r)])):
        if some:
            print(f"{title}: {' '.join(some)}")


def collect(source: Path) -> list[str]:
    """Takes over results from a folder: those that are missing here, or were made later than ours."""
    taken = []
    for c in work():
        theirs, ours = result(c, source), result(c)
        if theirs and (ours is None or theirs.get("ended", 0) > ours.get("ended", 0)):
            shared.put(source / c, RESULTS)
            taken.append(c)
    print(f"{len(taken)} chunks taken from {source}")
    return taken


def check(names: list[str]):
    """Whether the results are whole, for example after copying them."""
    chunks, bad = work(), []
    done = [c for c in names if result(c)]
    for c in done:
        r = result(c)
        wrong = [f for f, sha in r["files"].items() if not (RESULTS / c / f).exists() or sha256(RESULTS / c / f) != sha]
        if not c.endswith(TREES) and r["stamp"]["outlines"] == chunks[c]["outlines"] and r["buildings"] != chunks[c]["buildings"]:
            wrong.append(f"{r['buildings']} buildings instead of {chunks[c]['buildings']}")
        if wrong:
            bad.append(c)
            print(f"{c}: {', '.join(wrong)}")
    print(f"{len(done) - len(bad)} of {len(done)} results are whole")
    if bad:
        raise SystemExit(f"Delete the bad ones in {RESULTS} and run again.")
