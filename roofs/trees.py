"""Finds single trees in the scan of a chunk, and packs them into files for Sightline, one for each map tile of zoom 14.

A tree is a middle, a height, the radius of its crown and the height at which the crown starts. This stands apart from the buildings: it
needs neither outlines nor Roofer, and covers every square of the scan. The first levels of a scan file, a sixth of its bytes, show trees
as well as all of it does. How and how well: docs/2026-12-29-trees-national-design.md, which also has the layout of the files."""
import gzip
import hashlib
import json
import math
import multiprocessing
import os
import shutil
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import laspy
import numpy as np
from scipy import ndimage

from . import scan
from .pack import TO_MAP, ZOOM
from .places import PLAN, RESULTS, TREES, WORK, chunk_corner, chunk_name, corner, square_at, write_whole
from .scan import BUILDING, GROUND

# Raise it when trees of the same scan change. `status` then shows older ones as out of date.
METHOD = 1
FORMAT = 2  # of the files. 1 had finer units and was made for Ljubljana only
LEVELS = 3  # of the scan file: a point on most square metres
SHARE = 0.17  # of the bytes of a scan file that these levels take, as measured on random squares
AHEAD = 2  # squares fetched while another is worked on

LOWEST, HIGHEST = 3.0, 50.0  # metres; under it are bushes and cars, over it birds and wires
MARGIN = 20  # metres around a square, so that a crown on its edge is seen whole
SIZE = 1000 + 2 * MARGIN
VEGETATION = (4, 5)  # medium and high; low is grass
LEAST_AREA = 2  # square metres of crown
LEAST_ERROR = 2.0
LAYERS = 25  # of 2 m, to see where crowns start
GAP = 2.5  # metres over which a cell without points is taken to be like the nearest one with some
# How far around a top another is not taken for a tree of its own, by height. Taller trees are wider.
APART = ((3, 8, 3), (8, 15, 5), (15, 25, 7), (25, 99, 9))
# So far inside a wood fewer trees do, as no shadow of theirs reaches open ground that the trees in front do not shade already.
RIM = 12  # metres from a clearing
INSIDE, INSIDE_BLUR = ((3, 99, 9),), 1.5

STEPS, BAND = 4096, 32  # places on a map tile, 0.4 m each, and how many of them make a row of trees in the file
UNITS = np.array([0.5, 0.5, 0.25, 2, 1])  # metres: ground, height, radius, start of the crown, error


def sources() -> dict[str, list]:
    f = PLAN / "scan.json"
    return json.loads(f.read_text()) if f.exists() else {}


def chunks() -> dict[str, dict]:
    """The trees of each chunk that has any scan, also of those without buildings, by the name of the work: E450N120-trees."""
    squares = defaultdict(dict)
    for s, source in sources().items():
        squares[chunk_name(*(v // 1000 for v in corner(s))) + TREES][s] = source
    return {c: {"squares": len(of), "download_MB": round(sum(size for *_, size in of.values()) * SHARE / 1e6),
                "scan": hashlib.sha256(json.dumps(sorted(of.items())).encode()).hexdigest()[:16]}
            for c, of in sorted(squares.items(), key=lambda c: chunk_corner(c[0]))}


def stamp(about: dict) -> dict:
    return {"trees": METHOD, "format": FORMAT, "scan": about["scan"]}


def beside(square: str) -> list[str]:
    e, n = corner(square)
    return [square_at(e + dx * 1000, n + dy * 1000) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]


def filled(grid: np.ndarray) -> np.ndarray:
    """Gaps get the value of the nearest cell that has one."""
    at = ndimage.distance_transform_edt(np.isnan(grid), return_distances=False, return_indices=True)
    return grid[tuple(at)]


def useful(p, header, square: str):
    """The cell of 1 m, the height above the sea and the class of the points that say something here. Row 0 is in the south."""
    kind = np.asarray(p["classification"])
    some = (kind >= GROUND) & (kind <= BUILDING)
    (c, r), z = ((np.asarray(p[a])[some] * header.scales[i] + header.offsets[i] - o for i, (a, o) in enumerate(zip("XY", corner(square))))), \
        np.asarray(p["Z"])[some] * header.scales[2] + header.offsets[2]
    cell = np.clip(np.floor(r), 0, 999).astype(np.int32) * 1000 + np.clip(np.floor(c), 0, 999).astype(np.int32)
    return cell, z.astype(np.float32), kind[some]


def read(square: str, source: list | None, box: np.ndarray):
    """The points of a square, as far as they lie near the box, and how many bytes that took."""
    if path := scan.by_hand(square):
        with laspy.open(path) as f:
            return [useful(p, f.header, square) for p in f.chunk_iterator(2_000_000)], 0
    file = scan.CopcFile(source)
    wanted = scan.touching(scan.coarse(file.cubes, LEVELS), box)
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(lambda run: useful(file.points(run), file.header, square), scan.runs(wanted))), file.remote.fetched


def grids(points: list):
    """What the points say of each cell of a square: ground above the sea; the top of vegetation above it, 0 if there are only other points
    and NaN if there are none; whether there is a building; and how many points of vegetation lie in each layer of 2 m. None without ground."""
    ground, top = np.full(10**6, np.inf, np.float32), np.full(10**6, np.nan, np.float32)
    roof, layers = np.zeros(10**6, bool), np.zeros((LAYERS, 10**6), np.uint8)
    for cell, z, kind in points:
        np.minimum.at(ground, cell[kind == GROUND], z[kind == GROUND])
        roof[cell[kind == BUILDING]] = True
        top[cell] = 0
    if not np.isfinite(ground).any():
        return None
    ground = filled(np.where(np.isfinite(ground), ground, np.nan).reshape(1000, 1000)).ravel()
    for cell, z, kind in points:
        green = np.isin(kind, VEGETATION)
        cell, z = cell[green], z[green] - ground[cell[green]]
        np.maximum.at(top, cell, z)
        layer = (z / 2).astype(np.int32)
        ok = (z >= 0) & (layer < LAYERS)
        at, many = np.unique(layer[ok] * 10**6 + cell[ok], return_counts=True)
        layers.ravel()[at] = np.minimum(layers.ravel()[at] + many, 255)
    return ground.reshape(1000, 1000), top.reshape(1000, 1000), roof.reshape(1000, 1000), layers.reshape(LAYERS, 1000, 1000)


def around(square: str, known: dict):
    """The ground, the heights of trees and the layers of a square, with a margin from the squares beside it, as far as they are known."""
    ground, top = (np.full((SIZE, SIZE), np.nan, np.float32) for _ in range(2))
    roof, layers = np.zeros((SIZE, SIZE), bool), np.zeros((LAYERS, SIZE, SIZE), np.uint8)
    parts = (slice(0, MARGIN), slice(-MARGIN, None)), (slice(MARGIN, -MARGIN), slice(None)), (slice(-MARGIN, None), slice(0, MARGIN))
    for i, name in enumerate(beside(square)):
        if known.get(name):
            (to_c, from_c), (to_r, from_r) = parts[i // 3], parts[i % 3]
            for whole, part in zip((ground, top, roof, layers), known[name]):
                whole[..., to_r, to_c] = part[..., from_r, from_c]
    empty = np.isnan(top)
    tall = np.where(ndimage.distance_transform_edt(empty) <= GAP, filled(top), 0) if not empty.all() else np.zeros_like(top)
    # A roof with few points on it has more holes.
    thin = empty[MARGIN:-MARGIN, MARGIN:-MARGIN].mean() > 0.1
    return filled(ground), clean(tall, ndimage.binary_closing(roof, iterations=2 if thin else 1)), layers


def clean(tall: np.ndarray, built: np.ndarray) -> np.ndarray:
    """Heights of trees, 0 where there are none. Small gaps in a crown are closed."""
    out = np.where((tall >= LOWEST) & (tall <= HIGHEST), tall, 0.0)
    middle = ndimage.median_filter(out, 3)
    out = np.where((out == 0) & (middle >= LOWEST), middle, out)
    out[built] = 0
    return out


def shape(d2: np.ndarray, height, radius, start) -> np.ndarray:
    """Height of a crown at squared distances from its middle, 0 beside it. Sightline has the same in src/core/trees.ts."""
    middle = (height + start) / 2
    return np.where(d2 <= radius**2, middle + (height - middle) * np.sqrt(np.clip(1 - d2 / radius**2, 0, 1)), 0.0)


def deep(tall: np.ndarray) -> np.ndarray:
    """Which cells lie well inside a wood."""
    clearing = ndimage.binary_opening(tall == 0, np.ones((5, 5)))
    return ndimage.distance_transform_edt(~clearing) > RIM if clearing.any() else np.ones(tall.shape, bool)


def find(ground: np.ndarray, tall: np.ndarray, layers: np.ndarray) -> np.ndarray:
    """The trees in grids as `around` gives them, in rows as in `split`."""
    first, inside = split(ground, tall, layers), deep(tall)
    # Crowns are no circles, so what the first trees leave uncovered is looked through again. Not their rims, which are a cell wide.
    rest = ndimage.binary_opening((tall > 0) & (draw(first, len(tall)) == 0), np.ones((2, 2))) & ~inside
    second = split(ground, np.where(rest, tall, 0), layers)
    if not inside.any():
        return np.concatenate([first, second])
    few = split(ground, tall, layers, INSIDE, INSIDE_BLUR)
    within = lambda t: inside[np.clip(t[:, 1].astype(int), 0, len(tall) - 1), np.clip(t[:, 0].astype(int), 0, len(tall) - 1)]
    return np.concatenate([first[~within(first)], second[~within(second)], few[within(few)]])


def climb(smooth: np.ndarray, marks: np.ndarray) -> np.ndarray:
    """The marked top that each cell leads to when one always steps to the highest cell beside it."""
    size = len(smooth)
    edged = np.pad(smooth, 1, constant_values=-1)
    steps = [(0, 0), *((r, c) for r in (-1, 0, 1) for c in (-1, 0, 1) if r or c)]
    step = np.argmax([edged[1 + r:1 + r + size, 1 + c:1 + c + size] for r, c in steps], 0)
    rows, cols = np.mgrid[:size, :size]
    dr, dc = np.array(steps).T
    to = (rows + dr[step]) * size + cols + dc[step]
    # A small top that is no tree of its own has a higher one near.
    for r, c in np.argwhere((step == 0) & (marks == 0) & (smooth > 0)):
        a, b = max(0, r - 4), max(0, c - 4)
        window = smooth[a:r + 5, b:c + 5]
        r2, c2 = np.unravel_index(np.argmax(window), window.shape)
        to[r, c] = (a + r2) * size + b + c2
    to = to.ravel()
    while not np.array_equal(further := to[to], to):
        to = further
    return marks.ravel()[to].reshape(size, size)


def split(ground: np.ndarray, tall: np.ndarray, layers: np.ndarray, apart=APART, blur=1.0) -> np.ndarray:
    """The trees in grids one row for each: x and y in cells, ground, height, radius, start of the
    crown, and how far the real top may be off."""
    smooth = ndimage.gaussian_filter(tall, blur)
    tops = np.zeros(tall.shape, bool)
    for low, high, across in apart:
        r = across // 2
        disc = np.hypot(*np.mgrid[-r:r + 1, -r:r + 1]) <= across / 2
        tops |= (smooth == ndimage.maximum_filter(smooth, footprint=disc)) & (tall > 0) & (smooth >= low * 0.8) & (smooth < high * 0.8)
    marks, count = ndimage.label(tops, np.ones((3, 3)))
    if not count:
        return np.zeros((0, 7))
    crown = np.where(tall > 0, climb(smooth, marks), 0)
    rows, cols = np.nonzero(crown)
    of, high = crown[rows, cols] - 1, tall[rows, cols]
    area = np.bincount(of, minlength=count)
    many = np.maximum(area, 1)
    x, y = np.bincount(of, cols, count) / many + 0.5, np.bincount(of, rows, count) / many + 0.5
    # At its own top. Farther down it may touch the side of a taller one.
    tip = np.array(ndimage.center_of_mass(tops, marks, range(1, count + 1)))
    near = (rows - tip[of, 0])**2 + (cols - tip[of, 1])**2 <= 2.5**2
    height = np.zeros(count)
    np.maximum.at(height, of[near], high[near])
    radius = np.sqrt(area / np.pi)
    # The crown starts where the lowest twentieth of its points lies.
    points = np.zeros((count, LAYERS))
    for k in range(1, LAYERS):  # not the lowest, which has bushes and tall grass
        points[:, k] = np.bincount(of, layers[k][rows, cols], count)
    share = np.cumsum(points, 1) / np.maximum(points.sum(1, keepdims=True), 1)
    start = np.minimum(np.argmax(share >= 0.05, 1) * 2.0, height * 0.7)
    model = shape((cols + 0.5 - x[of])**2 + (rows + 0.5 - y[of])**2, height[of], radius[of], start[of])
    # Along the crest that makes the shadow, not at the ragged rim.
    crest = high >= 0.7 * height[of]
    error = np.bincount(of[crest], np.abs(model - high)[crest], count) / np.maximum(np.bincount(of[crest], minlength=count), 1)
    foot = ground[np.clip(y.astype(int), 0, len(ground) - 1), np.clip(x.astype(int), 0, len(ground) - 1)]
    out = np.stack([x, y, foot, height, radius, start, np.clip(error, LEAST_ERROR, 6)], 1)
    return out[area >= LEAST_AREA]


def draw(trees: np.ndarray, size: int) -> np.ndarray:
    """The heights these trees have on a grid, to compare them with the scan."""
    out = np.zeros((size, size))
    for x, y, _, height, radius, start, _ in trees:
        a, b, c, d = max(0, int(y - radius)), min(size, int(y + radius) + 2), max(0, int(x - radius)), min(size, int(x + radius) + 2)
        rows, cols = np.mgrid[a:b, c:d] + 0.5
        out[a:b, c:d] = np.maximum(out[a:b, c:d], shape((rows - y)**2 + (cols - x)**2, height, radius, start))
    return out


def of_square(square: str, known: dict) -> np.ndarray:
    """The trees whose middle lies in a square: east, north and the rest as in `split`."""
    found = find(*around(square, known))
    found = found[((found[:, :2] >= MARGIN) & (found[:, :2] < MARGIN + 1000)).all(1)]
    found[:, :2] += np.array(corner(square)) - MARGIN
    return found


def on_map(east, north) -> np.ndarray:
    """Places in steps of the map, counted from its corner."""
    lon, lat = TO_MAP.transform(east, north)
    s, n = np.sin(np.radians(lat)), 2**ZOOM * STEPS
    return np.stack([(np.asarray(lon) + 180) / 360 * n, (0.5 - np.log((1 + s) / (1 - s)) / (4 * math.pi)) * n], -1)


def tiles_under(square: str) -> set[tuple[int, int]]:
    """The map tiles that a square touches. It is smaller than a tile, so its corners tell."""
    e, n = corner(square)
    return set(map(tuple, (on_map([e, e + 1000, e, e + 1000], [n, n, n + 1000, n + 1000]) // STEPS).astype(int).tolist()))


def on_tiles(trees: np.ndarray) -> dict[tuple[int, int], np.ndarray]:
    """Trees by map tile, in the units of the file: x, y, ground, height, radius, start and error, all whole."""
    if not len(trees):
        return {}
    units = trees[:, 2:] / UNITS
    units[:, 4] = np.ceil(units[:, 4])  # rather too careful than too sure
    whole = np.column_stack([on_map(trees[:, 0], trees[:, 1]), units]).round().astype(np.int64)
    tiles, of = np.unique(whole[:, :2] // STEPS, axis=0, return_inverse=True)
    whole[:, :2] %= STEPS
    return {tuple(t): whole[of.ravel() == i] for i, t in enumerate(tiles.tolist())}


def varints(values: np.ndarray) -> bytes:
    """Seven bits in a byte, the lowest first, and the eighth says that more follow."""
    v = np.asarray(values, np.int64)
    parts = np.stack([v >> 7 * k for k in range(4)], 1)
    there = np.column_stack([np.ones(len(v), bool), parts[:, 1:] > 0])
    more = np.column_stack([there[:, 1:], np.zeros(len(v), bool)])
    return ((parts & 127) | more * 128)[there].astype(np.uint8).tobytes()


def encode(rows: np.ndarray) -> bytes:
    """Row by row of 13 m from north to south, and from west to east in each, so that the steps from one tree to the next are small."""
    rows = np.asarray(rows, np.int64).reshape(-1, 7)
    x, y, ground, height, radius, start, error = rows = rows[np.lexsort((*rows.T[::-1], rows[:, 1] // BAND))].T
    band = y // BAND
    east = np.diff(x, prepend=0)
    first = np.diff(band, prepend=-1) > 0
    east[first] = x[first]
    up = np.diff(ground, prepend=0)
    columns = np.bincount(band, minlength=STEPS // BAND), east, y % BAND, np.where(up < 0, -2 * up - 1, 2 * up), height, radius, start, error
    return gzip.compress(bytes([FORMAT]) + b"".join(map(varints, columns)), 9, mtime=0)


def decode(data: bytes) -> np.ndarray:
    raw = np.frombuffer(gzip.decompress(data), np.uint8)
    if raw[0] != FORMAT:
        raise ValueError(f"a file of trees in format {raw[0]} instead of {FORMAT}")
    raw = raw[1:].astype(np.int64)
    begin = np.flatnonzero(np.r_[True, raw[:-1] < 128])
    place = np.arange(len(raw)) - np.repeat(begin, np.diff(np.r_[begin, len(raw)]))
    v = np.add.reduceat((raw & 127) << 7 * place, begin)
    many, bands = v[:STEPS // BAND], STEPS // BAND
    east, y, up, height, radius, start, error = v[bands:].reshape(7, -1)
    band = np.repeat(np.arange(bands), many)
    x = np.cumsum(east)
    before = np.r_[0, x][np.cumsum(many) - many]  # what the rows before add up to
    return np.stack([x - np.repeat(before, many), band * BAND + y, np.cumsum((up >> 1) ^ -(up & 1)), height, radius, start, error], 1)


def merge(files: list) -> bytes:
    """One file from the parts of a map tile that lie in several chunks."""
    parts = [f.read_bytes() for f in files]
    return parts[0] if len(parts) == 1 else encode(np.concatenate([decode(p) for p in parts]))


def merge_to(job) -> int:
    files, out = job
    data = merge(files)
    out.write_bytes(data)
    return len(data)


def write_tiles(chunks: list[str], out: Path, jobs: int) -> tuple[int, int]:
    """The files of trees of these chunks, put together where a map tile lies in several. Returns how many files and bytes."""
    parts = defaultdict(list)
    for c in chunks:
        for f in sorted((RESULTS / c).glob("*.bin")):
            parts[f.name].append(f)
    out.mkdir()
    with ProcessPoolExecutor(jobs, multiprocessing.get_context("spawn")) as pool:
        return len(parts), sum(pool.map(merge_to, [(files, out / name) for name, files in parts.items()], chunksize=20))


def build(name: str, about: dict, say=print):
    """Finds the trees of a chunk and writes a folder of results: a file for each map tile, with the trees that stand in the chunk."""
    began, listed = time.time(), sources()
    own = [s for s in listed if chunk_name(*(v // 1000 for v in corner(s))) + TREES == name]
    # By columns, so that few squares are held at once.
    own, needed = sorted(own, key=corner), sorted({b for s in own for b in beside(s) if b in listed}, key=corner)
    (west, south), size = chunk_corner(name), 5000
    box = np.array([[west - MARGIN, south - MARGIN, west + size + MARGIN, south + size + MARGIN]], float)
    known, coming, tiles, empty, by_hand = {}, {}, {t: [] for s in own for t in tiles_under(s)}, [], []
    count = fetched = waited = 0

    def get(s: str):
        points, size = read(s, listed[s], box)
        return grids(points), size

    with ThreadPoolExecutor(AHEAD) as pool:
        for k, square in enumerate(own):
            t = time.time()
            # Those for the next one too, so that they come while this one is worked on.
            last = corner(beside(own[min(k + 1, len(own) - 1)])[-1])
            while needed and corner(needed[0]) <= last:
                s = needed.pop(0)
                coming[s] = pool.submit(get, s)
            for s in beside(square):
                if s in coming:
                    known[s], size = coming.pop(s).result()
                    fetched += size
            waited += time.time() - t
            if known[square] is None:
                empty.append(square)
                continue
            if scan.by_hand(square):
                by_hand.append(square)
            found = of_square(square, known)
            count += len(found)
            for tile, rows in on_tiles(found).items():
                tiles.setdefault(tile, []).append(rows)
            say(f"{square}: {len(found)} trees, {k + 1} of {len(own)} squares after {time.time() - began:.0f} s")
            for s in [s for s in known if not any(s in beside(o) for o in own[k + 1:])]:
                del known[s]
    new = WORK / name / "result"
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    for (x, y), parts in tiles.items():
        # A tile without trees gets a file too, as a missing one means that nothing is known there.
        (new / f"{x}-{y}.bin").write_bytes(encode(np.concatenate(parts) if parts else np.zeros((0, 7))))
    write_whole(new / "chunk.json", json.dumps({
        "chunk": name, "stamp": stamp(about), "trees": count, "squares": len(own),
        "old_scan": [s for s in own if listed[s][0] == scan.OLD and s not in by_hand], "no_scan": [], "no_ground": empty,
        "fetched_MB": round(fetched / 1e6), "began": round(began), "ended": round(time.time()), "seconds": {"waited for the scan": round(waited), "all": round(time.time() - began)},
        "files": {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(new.glob("*.bin"))}}, indent=1))
    # Only finished work is ever in the results.
    RESULTS.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(RESULTS / name, ignore_errors=True)
    os.rename(new, RESULTS / name)
    shutil.rmtree(WORK / name)
    say(f"done: {count} trees in {time.time() - began:.0f} s")
