"""Builds the demo page: the files in `site`, the map library, and the models of all finished chunks as triangles for the browser.

There is one file for each square of 1 km with models, gzipped. It holds the length of its head as a 32-bit number, the head as JSON, and then,
all little-endian: for each corner x, y, z as int16 in steps of STEP metres and the number of its building as uint16; then uint32 numbers of
corners, three for each triangle of roof, three for each triangle of wall, and two for each edge of a roof. x is east and y north of `origin`
(longitude, latitude), and z is above the ground at the building, so the terrain is not in it.

The trees are not in it. Sightline publishes them as `finish` makes them, one file for each map tile, and the page reads them there, as twice the
trees of the whole country would not fit on GitHub Pages. docs/2026-12-29-trees-national-design.md has their layout."""
import gzip
import json
import math
import multiprocessing
import shutil
import tarfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import mapbox_earcut
import numpy as np
import pyarrow.parquet as pq

from .get import download
from .pack import TO_MAP
from .places import CHUNK, DATA, HERE, RESULTS, TREES, chunk_corner, corner, write_whole

PAGE = HERE / "build/page"
STEP = 0.05
EARTH = 40_075_016.686
MAPLIBRE = "6.23.1"
MAPLIBRE_URL = f"https://registry.npmjs.org/maplibre-gl/-/maplibre-gl-{MAPLIBRE}.tgz"
MAPLIBRE_SHA = "4737512e1c38a5ca48213669e895c8bf22ee18c967917900117f829d9aef08cd"
MAPLIBRE_FILES = ("dist/maplibre-gl.mjs", "dist/maplibre-gl-shared.mjs", "dist/maplibre-gl-worker.mjs", "dist/maplibre-gl.css", "LICENSE.txt")
COLUMNS = ("id", "status", "scan", "height", "scan_height", "ground", "fit", "area")


def mercator(lon, lat):
    """East and north on the map, where the world is 1 wide."""
    s = np.sin(np.radians(lat))
    return np.asarray(lon) / 360, np.log((1 + s) / (1 - s)) / (4 * math.pi)


def triangles(points: list[list[float]], rings: list[list[int]]) -> list[int]:
    """A flat face, with holes, as triangles of the same corner numbers. Seen from the side it is widest on."""
    outer = rings[0]
    if len(rings) == 1 and len(outer) == 3:
        return outer
    x0, y0, z0 = points[outer[0]]
    normal = [0.0, 0.0, 0.0]
    for a, b in zip(outer[1:], outer[2:]):
        (ax, ay, az), (bx, by, bz) = points[a], points[b]
        ax, ay, az, bx, by, bz = ax - x0, ay - y0, az - z0, bx - x0, by - y0, bz - z0
        normal[0] += ay * bz - az * by
        normal[1] += az * bx - ax * bz
        normal[2] += ax * by - ay * bx
    away = max(range(3), key=lambda i: abs(normal[i]))
    u, v = (i for i in range(3) if i != away)
    if len(rings) == 1 and len(outer) == 4:
        # Most walls. Without a dent, any diagonal will do, and this is many times faster.
        q = [(points[i][u], points[i][v]) for i in outer]
        turns = [(q[i - 1][0] - q[i - 2][0]) * (q[i][1] - q[i - 1][1]) - (q[i - 1][1] - q[i - 2][1]) * (q[i][0] - q[i - 1][0]) for i in range(4)]
        if min(turns) > 0 or max(turns) < 0:
            a, b, c, d = outer
            return [a, b, c, a, c, d]
    corners = [i for r in rings for i in r]
    flat = np.array([(points[i][u], points[i][v]) for i in corners])
    return [corners[i] for i in mapbox_earcut.triangulate_float64(flat, np.cumsum([len(r) for r in rings], dtype=np.uint32)).tolist()]


def shapes(feature: dict, points: list[list[float]]):
    """Triangles of the roof and of the walls, and the edges of the roof. The floor is left out, as nobody sees it."""
    roof, wall, edges = [], [], set()
    for thing in feature["CityObjects"].values():
        for g in thing.get("geometry", []):
            if g["lod"] != "2.2":
                continue
            kinds = g["semantics"]["surfaces"]
            for shell, values in zip(g["boundaries"], g["semantics"]["values"]):
                for rings, v in zip(shell, values):
                    if (kind := kinds[v]["type"]) == "GroundSurface":
                        continue
                    (roof if kind == "RoofSurface" else wall).extend(triangles(points, rings))
                    if kind == "RoofSurface":
                        edges.update((min(a, b), max(a, b)) for r in rings for a, b in zip(r, r[1:] + r[:1]))
    return [np.array(roof, int), np.array(wall, int), np.array(sorted(edges), int).reshape(-1)]


def pack_square(square: str, items) -> tuple[bytes, dict]:
    """`items` as (row, corners as lon, lat, height, shapes)."""
    e, n = corner(square)
    lon, lat = TO_MAP.transform(e + 500, n + 500)
    metre = 1 / (EARTH * math.cos(math.radians(lat)))
    x0, y0 = mercator(lon, lat)
    points, owner, parts, at = [], [], ([], [], []), 0
    for i, (row, p, shape) in enumerate(items):
        x, y = mercator(p[:, 0], p[:, 1])
        points.append(np.stack([(x - x0) / metre, (y - y0) / metre, p[:, 2] - row["ground"]], 1))
        owner.append(np.full(len(p), i))
        for part, s in zip(parts, shape):
            part.append(s + at)
        at += len(p)
    corners = np.column_stack([np.rint(np.concatenate(points) / STEP), np.concatenate(owner)]).astype(int)
    if len(items) > 65535 or np.abs(corners[:, :3]).max() > 32767:
        raise ValueError(f"{square} does not fit in 16 bits")
    parts = [np.concatenate(p) for p in parts]
    used, places = np.unique(np.concatenate(parts), return_inverse=True)
    rows = [row for row, *_ in items]
    head = {"origin": [round(lon, 7), round(lat, 7)], "step": STEP, "corners": len(used), "roof": len(parts[0]), "wall": len(parts[1]), "edges": len(parts[2]),
            "buildings": {c: [r[c] for r in rows] for c in COLUMNS} | {
                "at": [[round(float(v), 6) for v in p[:, :2].mean(0)] for _, p, _ in items]}}
    text = json.dumps(head, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    data = len(text).to_bytes(4, "little") + text + corners[used].astype("<u2").tobytes() + places.astype("<u4").tobytes()
    lons, lats = np.concatenate([p[:, 0] for _, p, _ in items]), np.concatenate([p[:, 1] for _, p, _ in items])
    return gzip.compress(data, 9, mtime=0), {"box": [round(float(v), 5) for v in (lons.min(), lats.min(), lons.max(), lats.max())], "models": len(items)}


def convert(job) -> tuple[str, dict]:
    """Writes the file of one square, from its lines of CityJSON and its rows."""
    square, lines, rows, t, out = job
    items = []
    for line in lines:
        feature = json.loads(line)
        row = next(rows[i] for i in feature["CityObjects"] if i in rows)
        p = np.array(feature["vertices"], float).reshape(-1, 3) * t["scale"] + t["translate"]
        lon, lat = TO_MAP.transform(p[:, 0], p[:, 1])
        items.append((row, np.column_stack([lon, lat, p[:, 2]]), shapes(feature, p.tolist())))
    data, about = pack_square(square, items)
    (out / f"{square}.bin").write_bytes(data)
    return square, about


def read(chunk: str, out: Path) -> tuple[dict, list]:
    """What the page has to know about a chunk beforehand, and the work on its squares."""
    folder = RESULTS / chunk
    rows = {r["id"]: r for r in pq.read_table(folder / "buildings.parquet").to_pylist()}
    squares = {}
    with gzip.open(folder / "models.city.jsonl.gz", "rt") as f:
        t = json.loads(next(f))["transform"]
        for line in f:
            # The building comes first, then its part. Reading only its name saves most of the time.
            row = rows[line.split('"', 4)[3]]
            lines, own = squares.setdefault(row["square"], ([], {}))
            lines.append(line)
            own[row["id"]] = row
    e, n = chunk_corner(chunk)
    size = CHUNK * 1000
    edge = [[round(v, 6) for v in TO_MAP.transform(x, y)] for x, y in ((e, n), (e + size, n), (e + size, n + size), (e, n + size), (e, n))]
    about = {"name": chunk, "edge": edge, "status": dict(Counter(r["status"] for r in rows.values()))}
    return about, [(s, lines, own, t, out) for s, (lines, own) in sorted(squares.items())]


def page(jobs: int):
    every = sorted(p.parent.name for p in RESULTS.glob("*/chunk.json"))
    done, planted = [c for c in every if not c.endswith(TREES)], [c for c in every if c.endswith(TREES)]
    if not done:
        raise SystemExit("There are no results yet.")
    library = DATA / "tools" / MAPLIBRE_URL.split("/")[-1]
    download(MAPLIBRE_URL, MAPLIBRE_SHA, library)
    shutil.rmtree(PAGE, ignore_errors=True)
    shutil.copytree(HERE / "site", PAGE)
    (PAGE / "models").mkdir()
    (PAGE / "maplibre").mkdir()
    with tarfile.open(library) as t:
        for name in MAPLIBRE_FILES:
            (PAGE / "maplibre" / Path(name).name).write_bytes(t.extractfile(f"package/{name}").read())
    with ProcessPoolExecutor(jobs, multiprocessing.get_context("spawn")) as pool:
        # Spread by square, as a town has a hundred times the buildings of a valley.
        chunks = []
        for about, work in [read(c, PAGE / "models") for c in done]:
            chunks.append((about, pool.map(convert, work)))
        chunks = [about | {"squares": dict(squares)} for about, squares in chunks]
    trees = {"count": sum(json.loads((RESULTS / c / "chunk.json").read_text())["trees"] for c in planted),
             "tiles": sorted({f.stem for c in planted for f in (RESULTS / c).glob("*.bin")})}
    write_whole(PAGE / "models/index.json", json.dumps({"chunks": chunks, "trees": trees}, separators=(",", ":")))
    files = list((PAGE / "models").glob("*.bin"))
    print(f"{PAGE}: {len(done)} chunks, {sum(s['models'] for c in chunks for s in c['squares'].values())} models, "
          f"{len(files)} files of {sum(f.stat().st_size for f in files) / 1e6:.1f} MB; {trees['count']} trees in {len(trees['tiles'])} map tiles, at Sightline")
