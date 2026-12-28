"""A folder that several machines see, such as a network drive. The plan is read from there and results are put there. The work itself
stays on each machine's own disk, as locks do not hold over a network; each machine must do a part of its own."""
import shutil
from pathlib import Path

from .places import PLAN


def bring(source: Path, target: Path):
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    shutil.copyfile(source, part)
    part.replace(target)


def bring_plan(share: Path):
    theirs, ours = share / "plan/plan.json", PLAN / "plan.json"
    if not theirs.exists():
        raise SystemExit(f"There is no plan in {share / 'plan'}. Is the share there, and was the folder data/plan copied to it?")
    if ours.exists() and ours.read_bytes() != theirs.read_bytes():
        raise SystemExit(f"{PLAN} holds another plan than {share / 'plan'}. Move one of them away.")
    # The plan itself last, as it tells that the rest is there.
    bring(share / "plan/scan.json", PLAN / "scan.json")
    bring(theirs, ours)


def bring_chunks(share: Path, chunks: list[str]):
    for c in chunks:
        if not (target := PLAN / "chunks" / f"{c}.parquet").exists():
            bring(share / "plan/chunks" / target.name, target)


def put(result: Path, results: Path):
    """Copies the result of a chunk. chunk.json is what makes it count, so it goes first and comes last."""
    target = results / result.name
    (target / "chunk.json").unlink(missing_ok=True)
    for f in sorted(result.iterdir(), key=lambda f: f.name == "chunk.json"):
        bring(f, target / f.name)
