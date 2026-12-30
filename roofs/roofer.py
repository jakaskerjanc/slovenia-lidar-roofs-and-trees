"""Runs Roofer, and keeps one bad outline from costing its whole square."""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import shapely

from .places import ROOFER
from .plan import Building, boxes_of

SCALE = 0.001  # metres per unit in our CityJSON
PATIENCE = 3600  # seconds for one building


class RooferError(Exception):
    pass


def version() -> str:
    try:
        # It leaves a log in the folder it runs in, even for this.
        done = subprocess.run([ROOFER / "bin/roofer", "--version"], cwd=tempfile.gettempdir(), capture_output=True, text=True, timeout=60)
    except OSError as e:
        raise SystemExit(f"Roofer does not start ({e}). Run `get`.")
    if done.returncode:
        raise SystemExit(f"Roofer does not start: {done.stderr or done.stdout}")
    return (done.stdout or done.stderr).strip().splitlines()[0]


def patience(count: int) -> int:
    """Seconds for one run. Roofer takes most of an hour for a few buildings, or longer. A group is given up early, as its halves are tried
    again anyway; only a building by itself, which is then lost, gets the full time."""
    return PATIENCE if count == 1 else min(PATIENCE, 300 + count)


def once(buildings: list[Building], clouds: list[Path], work: Path, origin, jobs: int) -> tuple[dict, str]:
    """What Roofer made of the buildings, by id, with corners counted from `origin`, and its messages."""
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    (work / "outlines.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"eid": b.id}, "geometry": shapely.geometry.mapping(b.poly)} for b in buildings]}))
    boxes = boxes_of([b.poly for b in buildings])
    box = [f"{v:.0f}" for v in (*np.floor(boxes[:, :2].min(0)), *np.ceil(boxes[:, 2:].max(0)))]
    env = dict(os.environ, PROJ_DATA=str(ROOFER / "share/proj"), GDAL_DATA=str(ROOFER / "share/gdal"))
    try:
        done = subprocess.run([ROOFER / "bin/roofer", "-j", str(max(jobs, 2)), "--srs", "EPSG:3794", "--id-attribute", "eid", "--lod22", "--no-clear-insufficient",
                               "--box", *box, *clouds, work / "outlines.geojson", work / "out"], env=env, cwd=work, capture_output=True, text=True, timeout=patience(len(buildings)))
    except subprocess.TimeoutExpired:
        return {}, f"took more than {patience(len(buildings))} s"
    log = (done.stdout + done.stderr)[-1500:]
    if done.returncode:
        return {}, f"ended with {done.returncode}: {log}"
    out = {}
    for f in sorted((work / "out").rglob("*.city.jsonl")):
        head, *lines = f.read_text().splitlines()
        t = json.loads(head)["transform"]
        for line in lines:
            feature = json.loads(line)
            v = np.array(feature["vertices"], float).reshape(-1, 3) * t["scale"] + t["translate"]
            feature["vertices"] = np.round((v - origin) / SCALE).astype(int).tolist()
            for thing in feature["CityObjects"].values():
                thing.get("attributes", {}).pop("rf_t_run", None)
            out[feature["id"]] = feature
    shutil.rmtree(work)
    return out, log


def reconstruct(buildings: list[Building], clouds: list[Path], work: Path, origin, jobs: int, run=once) -> tuple[dict, dict]:
    """The models by id, and the ids Roofer cannot do, each with the reason. Roofer drops a whole square for one outline it does not
    like, and reports success. So what is left out is tried again in halves, until the bad outlines are found."""
    made, bad = {}, {}
    many = max(3, len(buildings) // 20)

    def go(group):
        out, log = run(group, clouds, work, origin, jobs)
        made.update(out)
        lost = [b for b in group if b.id not in out]
        if lost and len(group) == 1:
            bad[lost[0].id] = log
            if len(bad) > many:
                raise RooferError(f"Roofer fails on more than {many} of {len(buildings)} buildings, so the fault is hardly in the outlines. Last: {log}")
        elif lost:
            half = (len(lost) + 1) // 2
            for part in (lost[:half], lost[half:]):
                if part:
                    go(part)

    if buildings:
        go(buildings)
    return made, bad
