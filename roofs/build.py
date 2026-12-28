"""Does one chunk: fetches the scan around its buildings, makes the models, measures them, and writes one folder of results."""
import gzip
import hashlib
import json
import multiprocessing
import os
import shutil
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from scipy.ndimage import binary_dilation, label

from . import pack, plan, roofer, scan
from .places import PLAN, RESULTS, WORK, chunk_corner, corner, square_at, write_whole

# Raise it when results of the same inputs change. `status` then shows older chunks as out of date.
VERSION = 1
CELL = pack.CELL
ON_SCAN = 0.5   # an outline with building points on less than half of it is taken not to lie on a building
GOOD_FIT = 0.5  # metres, median
TOO_HIGH = 2.0  # metres of the model above everything in the scan
MODELLED = ("measured", "uncertain")
HEAD = {"type": "CityJSON", "version": "2.0", "CityObjects": {}, "vertices": [], "metadata": {"referenceSystem": "https://www.opengis.net/def/crs/EPSG/0/3794"}}


def touched(box) -> set[str]:
    w, s, e, n = box
    return {square_at(x * 1000, y * 1000) for x in range(int(w // 1000), int(e // 1000) + 1) for y in range(int(s // 1000), int(n // 1000) + 1)}


def heights(square: str, cloud: scan.Cloud) -> np.ndarray:
    """The highest building point in each cell, NaN where there is none. Row 0 is north."""
    e, n = corner(square)
    size = round(1000 / CELL)
    out = np.full(size * size, -np.inf)
    for xyz, cls in cloud.pieces():
        xyz = xyz[cls == scan.BUILDING]
        c, r = np.floor((xyz[:, 0] - e) / CELL).astype(int), np.floor((n + 1000 - xyz[:, 1]) / CELL).astype(int)
        ok = (c >= 0) & (c < size) & (r >= 0) & (r < size)
        np.maximum.at(out, r[ok] * size + c[ok], xyz[ok, 2])
    return np.where(np.isfinite(out), out, np.nan).reshape(size, size).astype(np.float32)


def covered(poly, grids: Path) -> float:
    """The share of an outline that has building points on it or right beside."""
    w, s, e, n = poly.bounds
    left, top = int(w // 1) - 1, int(-(-n // 1)) + 1
    shape = (int((top - s + 1) / CELL) + 1, int((e + 1 - left) / CELL) + 1)
    rows, cols = np.mgrid[:shape[0], :shape[1]]
    inside = shapely.contains_xy(poly, left + (cols + 0.5) * CELL, top - (rows + 0.5) * CELL)
    seen = binary_dilation(~np.isnan(pack.scan_window(grids, left, top, shape)), np.ones((3, 3)))
    return float(seen[inside].mean()) if inside.any() else 0.0


def without_outline(sample: np.ndarray, tree: shapely.STRtree) -> int:
    """How many groups of building points of the thin sample lie on no outline."""
    if not len(sample):
        return 0
    points = shapely.points(sample[:, :2])
    out = sample[np.isin(np.arange(len(points)), tree.query(points, predicate="dwithin", distance=1.5)[0], invert=True), :2]
    if not len(out):
        return 0
    c = np.floor((out - out.min(0)) / 6).astype(int)
    count = np.zeros(c.max(0) + 1, int)
    np.add.at(count, tuple(c.T), 1)
    parts, n = label(count > 0, np.ones((3, 3)))
    return int((np.bincount(parts.ravel(), count.ravel(), n + 1)[1:] >= 4).sum())


def fetch(squares: dict[str, np.ndarray], own: set[str], every, work: Path, say) -> dict:
    """The scan of each square near the given boxes, into clouds and grids. Goes on where an earlier try stopped."""
    sources, tree, out = json.loads((PLAN / "scan.json").read_text()), shapely.STRtree(every), {}
    for folder in ("clouds", "grids"):
        (work / folder).mkdir(parents=True, exist_ok=True)
    for s in sorted(squares):
        note = work / f"{s}.scan.json"
        if not note.exists():
            began = time.time()
            got = scan.fetch(s, sources.get(s), squares[s], corner(s))
            if got is None:
                out[s] = {"survey": None, "seconds": 0}
                say(f"{s}: there is no scan")
                continue
            cloud, sample, numbers = got
            if len(cloud):
                scan.write(work / "clouds" / f"{s}.laz", cloud)
            pack.write_grid(work / "grids" / f"{s}.npz", heights(s, cloud))
            del got, cloud  # not to hold two squares at once
            if s in own:
                numbers["without_outline"] = without_outline(sample, tree)
            write_whole(note, json.dumps(numbers | {"seconds": round(time.time() - began, 1)}))
            say(f"{s}: scan {numbers['survey']}, {numbers['fetched_bytes'] / 1e6:.0f} of {numbers['file_bytes'] / 1e6:.0f} MB in {time.time() - began:.0f} s")
        out[s] = json.loads(note.read_text())
    return out


def measure(job):
    """The rows, the models and the packed roofs of one square."""
    buildings, path, grids, origin, survey = job
    saved = json.loads(gzip.decompress(path.read_bytes()))
    rows, models, packed = [], [], []
    for b in buildings:
        row = {"id": b.id, "record": b.record, "square": b.square, "scan": survey, "area": round(b.poly.area, 1), "covered": round(covered(b.poly, grids), 3),
               "recorded_height": b.height, "height": None, "scan_height": None, "ground": None, "fit": None, "problem": None}
        feature = saved["made"].get(b.id)
        about = feature["CityObjects"][b.id].get("attributes", {}) if feature else {}
        outline, faces = pack.faces_of(feature, roofer.SCALE, origin) if feature else ([], [])
        # Roofer also calls the ones it skipped a success.
        if about.get("rf_success") and about.get("rf_extrusion_mode") != "skip" and outline and faces:
            fit, ground = pack.fit(grids, outline, faces), about["rf_h_ground"]
            # Roofer's own figure for the top is missing for some and metres off for others.
            top = max(r[:, 2].max() for f in faces for r in f)
            sure = (row["covered"] >= ON_SCAN and about["rf_extrusion_mode"] == "standard" and fit is not None and fit[0] <= GOOD_FIT
                    and top <= fit[1] + TOO_HIGH)
            row |= {"status": "measured" if sure else "uncertain", "ground": round(ground, 2), "height": round(top - ground, 2)}
            row |= {"fit": round(fit[0], 3), "scan_height": round(fit[1] - ground, 2)} if fit else {}
            about |= {"roofs_status": row["status"], "roofs_scan": survey, "roofs_fit": row["fit"]}
            models.append(json.dumps(feature, separators=(",", ":"), sort_keys=True))
            off, extras = pack.errors(grids, outline, faces)
            if on := pack.on_map(outline, faces, extras, off if sure else [max(v, pack.UNMEASURED) for v in off]):
                packed.append(on)
        elif survey is None:
            row["status"] = "no scan"
        elif b.id in saved["bad"] or row["covered"] >= ON_SCAN:
            row |= {"status": "failed", "problem": saved["bad"].get(b.id, "no roof from Roofer")}
        else:
            row["status"] = "not on scan"
        rows.append(row)
    return rows, models, packed


SCHEMA = pa.schema([(n, pa.string()) for n in ("id", "record", "square", "scan", "status")] + [(n, pa.float64()) for n in ("area", "covered", "recorded_height", "height", "scan_height", "ground", "fit")]
                   + [("problem", pa.string())])


def stamp(chunk: str, about: dict, version: str) -> dict:
    """What a result depends on, to tell whether it is out of date."""
    return {"pipeline": VERSION, "roofer": version, "outlines": about["outlines"]}


def build(chunk: str, about: dict, version: str, jobs: int, say=print):
    began, work, origin = time.time(), WORK / chunk, np.array([*chunk_corner(chunk), 0], float)
    mark = stamp(chunk, about, version)
    # What an earlier try left is of use only if it was made of the same things.
    if work.exists() and (not (work / "stamp.json").exists() or json.loads((work / "stamp.json").read_text()) != mark):
        shutil.rmtree(work)
    write_whole(work / "stamp.json", json.dumps(mark))
    buildings, every = plan.load(chunk)
    boxes = plan.boxes_of([b.poly for b in buildings])
    needed = {}
    for i, b in enumerate(boxes):
        for s in touched(b):
            needed.setdefault(s, []).append(i)
    own = {}
    for b in buildings:
        own.setdefault(b.square, []).append(b)
    scans = fetch({s: boxes[i] for s, i in needed.items()}, set(own), every, work, say)
    fetched = time.time()
    for s, group in sorted(own.items()):
        path = work / "models" / f"{s}.json.gz"
        if path.exists():
            continue
        t = time.time()
        near = sorted(set().union(*(touched(b) for b in plan.boxes_of([b.poly for b in group]))))
        clouds = [c for n in near if (c := work / "clouds" / f"{n}.laz").exists()]
        made, bad = roofer.reconstruct(group, clouds, work / "roofer", origin, jobs) if clouds else ({}, {})
        write_whole(path, gzip.compress(json.dumps({"made": made, "bad": bad}).encode(), 1))
        say(f"{s}: {len(made)} of {len(group)} buildings through Roofer in {time.time() - t:.0f} s")
    modelled = time.time()
    tasks = [(group, work / "models" / f"{s}.json.gz", work / "grids", origin, scans[s]["survey"]) for s, group in sorted(own.items())]
    with ProcessPoolExecutor(min(jobs, len(tasks)), multiprocessing.get_context("spawn")) as pool:
        parts = list(pool.map(measure, tasks))
    rows = [r for p in parts for r in p[0]]
    head = HEAD | {"transform": {"scale": [roofer.SCALE] * 3, "translate": origin.tolist()}}
    new = work / "result"
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    lines = [json.dumps(head, separators=(",", ":"), sort_keys=True), *(m for p in parts for m in p[1])]
    (new / "models.city.jsonl.gz").write_bytes(gzip.compress(("\n".join(lines) + "\n").encode(), 9, mtime=0))
    (new / "sightline.json.gz").write_bytes(gzip.compress(json.dumps([b for p in parts for b in p[2]], separators=(",", ":")).encode(), 9, mtime=0))
    pq.write_table(pa.Table.from_pylist(rows, SCHEMA), new / "buildings.parquet")
    mine = {s: scans[s] for s in sorted(own)}
    write_whole(new / "chunk.json", json.dumps({
        "chunk": chunk, "stamp": mark, "buildings": len(rows), "status": dict(sorted(Counter(r["status"] for r in rows).items())),
        "without_outline": sum(s.get("without_outline", 0) for s in mine.values()),
        "old_scan": [s for s, v in mine.items() if v["survey"] == scan.OLD], "no_scan": [s for s, v in mine.items() if v["survey"] is None],
        "fetched_MB": round(sum(s.get("fetched_bytes", 0) for s in scans.values()) / 1e6),
        # Of the last try only, if there were several.
        "began": round(began), "ended": round(time.time()),
        "seconds": {"scan": round(sum(s["seconds"] for s in scans.values())), "roofer": round(modelled - fetched), "rest": round(time.time() - modelled)},
        "files": {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(new.iterdir())}}, indent=1))
    # Only a finished chunk is ever in the results.
    RESULTS.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(RESULTS / chunk, ignore_errors=True)
    os.rename(new, RESULTS / chunk)
    shutil.rmtree(work)
    say(f"done: {len(rows)} buildings in {time.time() - began:.0f} s")
