"""Runs the trial: python -m roofs.trial [place ...]. Squares that are done are skipped, so it can stop and go on."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import shapely
from scipy.ndimage import label

from . import outlines, scan
from .places import TRIAL, corner, square_at

ROOT = Path(__file__).parent.parent
BUILD, ROOFER = ROOT / "build", ROOT / "data/tools/roofer"
MARGIN = 10.0  # metres of ground around a building
CELL = 0.5
JOBS = "6"


def boxes_of(buildings) -> np.ndarray:
    return np.array([b.poly.bounds for b in buildings]) + [-MARGIN, -MARGIN, MARGIN, MARGIN]


def touched(box) -> set[str]:
    w, s, e, n = box
    return {square_at(x * 1000, y * 1000) for x in range(int(w // 1000), int(e // 1000) + 1) for y in range(int(s // 1000), int(n // 1000) + 1)}


def heights(square: str, xyz) -> np.ndarray:
    """The highest building point in each cell, NaN where there is none. Row 0 is north."""
    e, n = corner(square)
    size = round(1000 / CELL)
    c, r = np.floor((xyz[:, 0] - e) / CELL).astype(int), np.floor((n + 1000 - xyz[:, 1]) / CELL).astype(int)
    ok = (c >= 0) & (c < size) & (r >= 0) & (r < size)
    out = np.full(size * size, -np.inf)
    np.maximum.at(out, r[ok] * size + c[ok], xyz[ok, 2])
    return np.where(np.isfinite(out), out, np.nan).reshape(size, size).astype(np.float32)


def covered(poly, xyz, tree) -> float:
    """The share of an outline, in cells of 1 m, that has building points on it or right beside."""
    w, s, e, n = poly.bounds
    gx, gy = np.meshgrid(np.arange(w + 0.5, e, 1.0), np.arange(s + 0.5, n, 1.0))
    inside = shapely.contains_xy(poly, gx, gy)
    if not inside.any():
        return 0.0
    d, _ = tree.query(np.stack([gx[inside], gy[inside]], 1), distance_upper_bound=0.8)
    return float(np.isfinite(d).mean())


def without_outline(sample: np.ndarray, every) -> dict:
    """Building points of the thin sample that lie on no outline, and how many buildings they may be."""
    if not len(sample):
        return {"sample_points": 0, "sample_outside": 0, "maybe_missing": 0}
    points = shapely.points(sample[:, :2])
    on = np.zeros(len(points), bool)
    on[np.unique(shapely.STRtree(points).query([p.buffer(1.5) for p in every], predicate="intersects")[1])] = True
    out = sample[~on, :2]
    groups = 0
    if len(out):
        c = np.floor((out - out.min(0)) / 6).astype(int)
        count = np.zeros(c.max(0) + 1, int)
        np.add.at(count, tuple(c.T), 1)
        parts, n = label(count > 0, np.ones((3, 3)))
        groups = int(sum(count[parts == i].sum() >= 4 for i in range(1, n + 1)))
    return {"sample_points": len(points), "sample_outside": int((~on).sum()), "maybe_missing": groups}


def roofer(square: str, buildings, clouds) -> float:
    work = BUILD / "tmp" / square
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    outlines.write(work / "outlines.geojson", buildings)
    boxes = boxes_of(buildings)
    env = dict(os.environ, PROJ_DATA=str(ROOFER / "share/proj"), GDAL_DATA=str(ROOFER / "share/gdal"))
    box = [f"{v:.0f}" for v in (*boxes[:, :2].min(0), *boxes[:, 2:].max(0))]
    began = time.time()
    done = subprocess.run([ROOFER / "bin/roofer", "-j", JOBS, "--srs", "EPSG:3794", "--id-attribute", "eid", "--lod22", "--no-clear-insufficient",
                           "--box", *box, *clouds, work / "outlines.geojson", work / "out"], env=env, cwd=work, capture_output=True, text=True)
    took = time.time() - began
    if done.returncode:
        sys.exit(f"Roofer failed on {square}:\n{(done.stdout + done.stderr)[-3000:]}")
    head, features = None, {}
    for f in sorted((work / "out").rglob("*.city.jsonl")):
        lines = f.read_text().splitlines()
        meta = json.loads(lines[0])
        meta.get("metadata", {}).pop("referenceDate", None)
        if head is not None and head["transform"] != meta["transform"]:
            sys.exit(f"{square}: Roofer's files do not fit together")
        head = meta
        for line in lines[1:]:
            feature = json.loads(line)
            for thing in feature["CityObjects"].values():
                thing.get("attributes", {}).pop("rf_t_run", None)
            features[feature["id"]] = feature
    # Roofer also ends with "success" when it has given up on a square.
    if lost := {b.id for b in buildings} - features.keys():
        sys.exit(f"Roofer left out {len(lost)} of {len(buildings)} buildings on {square}, such as {min(lost)}:\n{(done.stdout + done.stderr)[-3000:]}")
    target = BUILD / "models" / f"{square}.city.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(json.dumps(x, separators=(",", ":"), sort_keys=True) for x in [head, *(features[k] for k in sorted(features))]) + "\n")
    shutil.rmtree(work)
    return took


def run(place: str, squares: list[str]):
    from scipy.spatial import cKDTree

    buildings, every = outlines.load(squares)
    boxes = boxes_of(buildings)
    needed = {}
    for i, b in enumerate(boxes):
        for s in touched(b):
            needed.setdefault(s, []).append(i)
    for folder in ("clouds", "grids", "stats"):
        (BUILD / folder).mkdir(parents=True, exist_ok=True)
    print(f"{place}: {len(buildings)} buildings, scan squares {len(needed)}", flush=True)
    for s in sorted(needed):
        stats = BUILD / "stats" / f"{s}.fetch.json"
        if stats.exists():
            continue
        began = time.time()
        try:
            xyz, cls, sample, numbers = scan.fetch(s, boxes[needed[s]], corner(s))
        except scan.Missing:
            stats.write_text(json.dumps({"square": s, "missing": True}))
            print(f"  {s}: not in the open copy", flush=True)
            continue
        numbers |= {"square": s, "seconds": time.time() - began, "core": s in squares}
        if s in squares:
            numbers |= without_outline(sample, every)
        scan.write(BUILD / "clouds" / f"{s}.laz", xyz, cls)
        np.save(BUILD / "grids" / f"{s}.npy", heights(s, xyz[cls == scan.BUILDING]))
        stats.write_text(json.dumps(numbers))
        print(f"  {s}: fetched {numbers['fetched_bytes'] / 1e6:.0f} of {numbers['file_bytes'] / 1e6:.0f} MB in {numbers['seconds']:.0f} s, kept {len(xyz)} points", flush=True)
    for s in squares:
        stats = BUILD / "stats" / f"{s}.roofs.json"
        own = [b for b in buildings if b.square == s]
        if stats.exists() or not own:
            continue
        near = sorted(set().union(*(touched(b) for b in boxes_of(own))))
        clouds = [BUILD / "clouds" / f"{t}.laz" for t in near if (BUILD / "clouds" / f"{t}.laz").exists()]
        took = roofer(s, own, clouds)
        import laspy
        parts = [laspy.read(c) for c in clouds]
        xy = np.concatenate([np.stack([p.x, p.y], 1)[np.asarray(p.classification) == scan.BUILDING] for p in parts])
        tree = cKDTree(xy)
        rows = [{"id": b.id, "square": s, "place": place, "area": round(b.poly.area, 1), "height": b.height, "record": b.record,
                 "covered": round(covered(b.poly, xy, tree), 3)} for b in own]
        stats.write_text(json.dumps({"square": s, "seconds": took, "buildings": rows}))
        print(f"  {s}: {len(own)} buildings through Roofer in {took:.0f} s", flush=True)


if __name__ == "__main__":
    for name in sys.argv[1:] or TRIAL:
        run(name, TRIAL[name])
    print("done")
