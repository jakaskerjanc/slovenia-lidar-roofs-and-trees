"""Measures how far a model is from the scan, and packs models into the roof files of Sightline, one per map tile of zoom 14. From
scripts/ljubljana-roofs.py of Sightline, which also says how src/data/roofs.ts reads them."""
import gzip
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from pyproj import Transformer
from scipy.ndimage import binary_dilation, binary_erosion, find_objects, label, maximum_filter, minimum_filter

VERSION = 1
ZOOM, UNITS = 14, 16384
CELL = 0.5  # metres per cell of the scan grids, which cover 1 km each
LEAST_ERROR = 1.0
# Where the scan has too little on a building to compare.
UNMEASURED = 3.0
# Parts of the scan that stand out of the model by this much more than the rest of the roof are kept apart, with their place.
STANDS_OUT = 0.5
TO_MAP = Transformer.from_crs(3794, 4326, always_xy=True)


def faces_of(feature: dict, scale, translate):
    """The outline rings and the roof faces of a building, as arrays of east, north, height."""
    points = np.array(feature["vertices"], float).reshape(-1, 3) * scale + translate
    outline, faces = [], []
    for thing in feature["CityObjects"].values():
        for g in thing.get("geometry", []):
            if g["lod"] == "0":
                outline = [points[r] for r in g["boundaries"][0]]
            elif g["lod"] == "2.2":
                kinds = g["semantics"]["surfaces"]
                for shell, values in zip(g["boundaries"], g["semantics"]["values"]):
                    faces += [[points[r] for r in rings] for rings, v in zip(shell, values) if kinds[v]["type"] == "RoofSurface"]
    return outline, faces


def fill(rings, left: float, top: float, shape) -> np.ndarray:
    """Which cells of a window have their middle in a polygon with holes."""
    picture = Image.new("1", (shape[1], shape[0]))
    draw = ImageDraw.Draw(picture)
    for i, r in enumerate(rings):
        draw.polygon([(x, y) for x, y in zip((r[:, 0] - left) / CELL - 0.5, (top - r[:, 1]) / CELL - 0.5)], fill=0 if i else 1)
    return np.asarray(picture)


def write_grid(path: Path, grid: np.ndarray):
    part = path.with_name("part." + path.name)
    np.savez_compressed(part, grid)
    part.replace(path)


@lru_cache(8)
def grid_of(path: Path) -> np.ndarray | None:
    return np.load(path)["arr_0"] if path.exists() else None


def scan_window(grids: Path, left: int, top: int, shape) -> np.ndarray:
    """Heights of buildings in the scan, NaN elsewhere. Left and top in metres, on whole cells."""
    out = np.full(shape, np.nan, np.float32)
    x0, y0, n = round(left / CELL), round(-top / CELL), round(1000 / CELL)
    for tx in range(x0 // n, (x0 + shape[1] - 1) // n + 1):
        for ty in range(y0 // n, (y0 + shape[0] - 1) // n + 1):
            grid = grid_of(grids / f"{tx}_{-ty - 1}.npz")
            if grid is None:
                continue
            a, b = max(x0, tx * n), min(x0 + shape[1], tx * n + n)
            c, d = max(y0, ty * n), min(y0 + shape[0], ty * n + n)
            out[c - y0:d - y0, a - x0:b - x0] = grid[c - ty * n:d - ty * n, a - tx * n:b - tx * n]
    return out


def drawn(grids: Path, outline, faces):
    """Left, top, and the heights of the scan and of the model on the same cells."""
    corners = np.concatenate(outline)
    left, top = math.floor(corners[:, 0].min()) - 2, math.ceil(corners[:, 1].max()) + 2
    shape = (int((top - corners[:, 1].min() + 2) / CELL) + 1, int((corners[:, 0].max() + 2 - left) / CELL) + 1)
    scan = scan_window(grids, left, top, shape)
    model = np.full(shape, np.nan)
    rows, cols = np.mgrid[:shape[0], :shape[1]]
    east, north = left + (cols + 0.5) * CELL, top - (rows + 0.5) * CELL
    for rings in faces:
        p = np.concatenate(rings)
        middle = p.mean(0)
        slope, *_ = np.linalg.lstsq(np.c_[p[:, :2] - middle[:2], np.ones(len(p))], p[:, 2] - middle[2], rcond=None)
        cells = fill(rings, left, top, shape)
        # Never beyond the corners, however thin the face.
        plane = middle[2] + slope[2] + slope[0] * (east[cells] - middle[0]) + slope[1] * (north[cells] - middle[1])
        model[cells] = np.clip(plane, p[:, 2].min(), p[:, 2].max())
    return left, top, scan, model


def fit(grids: Path, outline, faces):
    """The typical (median) distance in height between the model and the scan, without the outer metre, where a step sideways looks like
    an error in height, and the height of the highest thing in the scan. None if the scan has too little."""
    _, _, scan, model = drawn(grids, outline, faces)
    near = np.sort(scan[binary_dilation(~np.isnan(model), iterations=2) & ~np.isnan(scan)])
    inside = binary_erosion(~np.isnan(model), iterations=2) & ~np.isnan(scan)
    if inside.sum() < 12:
        return None
    # Not the very highest, which may be a bird or a wire.
    return float(np.median(np.abs(scan - model)[inside])), float(near[-4])


def errors(grids: Path, outline, faces):
    """How far the real roof may be below and above the model, how far the scan's highest point is above the model's, and the
    places where the scan has more than the model, such as spires and chimneys, as squares with the height of their top."""
    left, top, scan, model = drawn(grids, outline, faces)
    inside = ~np.isnan(model) & ~np.isnan(scan)
    if inside.sum() < 12:
        return (UNMEASURED, UNMEASURED, UNMEASURED), []
    # A step in the roof may be a metre off sideways, which is no error in height.
    highest = maximum_filter(np.where(np.isnan(model), -np.inf, model), 5)
    lowest = minimum_filter(np.where(np.isnan(model), np.inf, model), 5)
    above, below = np.where(inside, scan - highest, -np.inf), (lowest - scan)[inside & binary_erosion(~np.isnan(model), iterations=2)]
    up = max(LEAST_ERROR, np.percentile(above[inside], 95))
    parts, _ = label(above > up + STANDS_OUT, np.ones((3, 3)))
    extras = []
    for i, (r, c) in enumerate(find_objects(parts), 1):
        cells = scan[r, c][parts[r, c] == i]
        if len(cells) < 4:  # under a square metre, so perhaps a bird or a wire
            continue
        x0, x1, y0, y1 = left + (c.start - 1) * CELL, left + (c.stop + 1) * CELL, top - (r.stop + 1) * CELL, top - (r.start - 1) * CELL
        height = cells.max() + STANDS_OUT
        extras.append(np.array([[x0, y0, height], [x1, y0, height], [x1, y1, height], [x0, y1, height]], float))
    down = np.percentile(below, 98) if len(below) >= 12 else LEAST_ERROR
    over = np.sort(scan[inside])[-4] - max(r[:, 2].max() for f in faces for r in f)
    return tuple(float(max(LEAST_ERROR, v)) for v in (down, up, over)), extras


def on_map(outline, faces, extras, off):
    """A building in the units of the map: outline, faces, extras, and its errors in decimetres. None if rounding leaves nothing."""
    rings = [*outline, *(r for f in faces for r in f), *extras]
    p = np.concatenate(rings)
    lon, lat = TO_MAP.transform(p[:, 0], p[:, 1])
    s, n = np.sin(np.radians(lat)), 2**ZOOM * UNITS
    x, y = (lon + 180) / 360 * n, (0.5 - np.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
    points = np.stack([x, y, p[:, 2] * 10], 1).round().astype(int).tolist()
    at = 0

    def place(r):
        """The next ring, without corners that rounding put in the same place."""
        nonlocal at
        at += len(r)
        ring = points[at - len(r):at]
        return [q for i, q in enumerate(ring) if q != ring[i - 1]]

    flat = [r for r in map(place, outline) if len(r) > 2]
    roofs = [[place(r) for r in f] for f in faces]
    # Holes go with a face that has vanished.
    roofs = [[r for r in f if len(r) > 2] for f in roofs if len(f[0]) > 2]
    extras = [place(r) for r in extras]
    return (flat, roofs, extras, [round(v * 10) for v in off]) if flat and roofs else None


def tiles_of(building):
    """The map tiles a building lies in, each with what it gets: all of it where its middle is, elsewhere only the outline."""
    outline, faces, extras, off = building
    edge = np.array(outline[0])
    home = tuple((edge[:, :2].mean(0) // UNITS).astype(int).tolist())
    (x0, y0), (x1, y1) = (edge[:, :2].min(0) // UNITS).tolist(), (edge[:, :2].max(0) // UNITS).tolist()
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            yield (x, y), building if (x, y) == home else (outline, [], [], off)


def varints(values) -> bytes:
    out = bytearray()
    for v in values:
        while v > 127:
            out.append(v & 127 | 128)
            v >>= 7
        out.append(v)
    return bytes(out)


def encode(tile, buildings) -> bytes:
    """`buildings` as (outline, faces, extras, errors), without faces where another tile has them. See the plan for the layout."""
    # Neighbours next to each other in the file make smaller differences.
    buildings = sorted(buildings, key=lambda b: (b[0][0][0][1] // 1024, b[0][0][0][0]))
    shape, points = [], []
    for outline, faces, extras, off in buildings:
        numbers, corner = {}, {}
        for rings in faces:
            for r in rings:
                for x, y, z in r:
                    corner.setdefault((x, y), (x, y, z))

        def ring(r):
            shape.append(len(r))
            for p in r:
                shape.append(numbers.setdefault(tuple(p), len(numbers)))

        shape.extend([*off, len(outline), len(faces), len(extras)])
        for r in outline:
            ring([corner.get(tuple(p[:2]), p) for p in r])
        for rings in faces:
            shape.append(len(rings))
            for r in rings:
                ring(r)
        for r in extras:
            ring(r)
        points += numbers
    a = np.array(points) - [tile[0] * UNITS, tile[1] * UNITS, 0]
    steps = np.diff(a, axis=0, prepend=np.zeros((1, 3), int))
    steps = np.where(steps < 0, -2 * steps - 1, 2 * steps)
    body = varints(shape)
    raw = bytes([VERSION]) + varints([len(buildings), len(body)]) + body + b"".join(varints(steps[:, i].tolist()) for i in range(3))
    return gzip.compress(raw, 9, mtime=0)
