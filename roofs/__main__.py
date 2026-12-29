import argparse
import os
from pathlib import Path


def main():
    cores = len(os.sched_getaffinity(0))
    p = argparse.ArgumentParser(prog="roofs", description="Measured roofs and trees for all of Slovenia. In order: get, prepare, run, finish.")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("get", help="download Roofer and EUBUCCO's outlines").add_argument("--tools-only", action="store_true", help="only Roofer")
    c = commands.add_parser("prepare", help="cut the country into chunks; needed once, the plan folder can be copied to other machines")
    c.add_argument("--outlines", choices=("eubucco", "gurs"), default="eubucco", help="gurs: files put by hand in outlines/gurs")
    c.add_argument("--crs", help="coordinate system of the outlines if the file does not say, such as EPSG:3794")
    for name, about in (("run", "do chunks that are not done yet; can be stopped at any time and started again"), ("status", "what is done and what is left"),
                        ("check", "whether results are whole, for example after copying")):
        c = commands.add_parser(name, help=about)
        c.add_argument("chunks", nargs="*", help="such as E450N120 for its buildings or E450N120-trees for its trees; all if none is given")
        c.add_argument("--only", choices=("buildings", "trees"))
        c.add_argument("--part", help="only one of several equal parts, such as 2/5; the same on every machine")
        if name == "run":
            c.add_argument("--limit", type=int, help="at most so many chunks")
            c.add_argument("--workers", type=int, default=1, help="chunks at the same time (default 1); each takes up to 4 GB of memory")
            c.add_argument("--jobs", type=int, help=f"cores for each worker (default: all {cores}, shared)")
            c.add_argument("--again", action="store_true", help="also chunks made with an older version or other outlines")
            c.add_argument("--better", action="store_true", help="also chunks for which a newer scan has come since")
            c.add_argument("--share", type=Path, help="a folder that several machines see: take the plan from it, skip what is done there, put results there")
        if name == "status":
            c.add_argument("--left", action="store_true", help="print only the names of the chunks that are left")
    commands.add_parser("collect", help="take over results from another folder, those that are missing here or newer").add_argument("folder", type=Path)
    commands.add_parser("finish", help="put all results together")
    commands.add_parser("page", help="build the demo page in build/page, from the results only")
    a = p.parse_args()

    if a.command == "page":
        # Needs a library that only the development setup has.
        from . import page
        return page.page(cores)
    from . import finish, get, plan, run, share
    from .places import TREES
    if a.command == "get":
        get.get(not a.tools_only)
    elif a.command == "prepare":
        plan.prepare(a.outlines, a.crs)
    elif a.command == "finish":
        finish.finish(cores)
    elif a.command == "collect":
        run.collect(a.folder)
    else:
        there = a.share if a.command == "run" else None
        if there:
            share.bring_plan(there)
        names = run.choose(a.chunks, a.part, a.only)
        if a.command == "run":
            todo = run.to_do(names, a.again, a.better, there and there / "results")[:a.limit]
            if there:
                share.bring_chunks(there, [c for c in todo if not c.endswith(TREES)])
            print(f"{len(todo)} chunks to do")
            run.run(todo, a.workers, a.jobs or max(1, cores // a.workers), there)
        elif a.command == "check":
            run.check(names)
        elif a.left:
            print(*run.to_do(names))
        else:
            run.status(names)


if __name__ == "__main__":
    main()
