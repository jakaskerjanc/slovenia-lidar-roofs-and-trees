"""Building outlines of the whole country, from either of two sources, cleaned so that Roofer can use them."""
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from pyproj import Transformer

from .places import square_at

# Both hold the state's outlines. EUBUCCO's copy can be fetched by a script but has a share-alike licence.
EUBUCCO = {
    "SI03.parquet": ("https://s3.eubucco.com/eubucco/v0.2/buildings/parquet/nuts_id=SI03/SI03.parquet", "5a8c2b05265f2a977281f3e094c48b7961c4d1cfa9064d3a7298470b18b8b188"),
    "SI04.parquet": ("https://s3.eubucco.com/eubucco/v0.2/buildings/parquet/nuts_id=SI04/SI04.parquet", "f5095c9a69b0e164fd712ffb5f341ff4e86d3edd494202f780d2e81808ae2667"),
}
LICENCES = {"eubucco": "EUBUCCO v0.2, ODbL 1.0 (share-alike), from GURS and others", "gurs": "Geodetska uprava Republike Slovenije, CC BY 4.0"}
LEAST = 4.0  # square metres
COUNTRY = (370_000, 25_000, 630_000, 200_000)


def from_eubucco(files: list[Path]):
    """Ids, the state's numbers, recorded heights and outlines (EPSG:3794)."""
    t = pa.concat_tables([pq.read_table(f, columns=["id", "geometry_source", "geometry_source_id", "height", "height_source", "geometry"]) for f in files])
    t = t.sort_by("id")
    of_state = np.array(t["geometry_source"].to_pylist()) == "gov-slovenia"
    records = [r if s else None for r, s in zip(t["geometry_source_id"].to_pylist(), of_state)]
    # Other heights are guesses.
    known = np.array(t["height_source"].to_pylist()) == "gov-slovenia"
    heights = np.where(known, t["height"].to_numpy(zero_copy_only=False).astype(float), np.nan)
    return t["id"].to_pylist(), records, heights, to_map(shapely.from_wkb(t["geometry"].to_numpy(zero_copy_only=False)), 3035)


def from_gurs(files: list[Path], crs=None):
    """The same from GURS's own file, in any format GDAL reads. The number of the building is in EID_STAVBA."""
    import pyogrio.raw

    ids, heights, polys = [], [], []
    for f in files:
        meta, _, shapes, fields = pyogrio.raw.read(f)
        by_name = {n.upper(): v for n, v in zip(meta["fields"], fields)}
        if "EID_STAVBA" not in by_name:
            raise SystemExit(f"{f.name} has no field EID_STAVBA, only {', '.join(meta['fields'])}")
        ids += [str(v) for v in by_name["EID_STAVBA"]]
        top, ground = (by_name.get(k) for k in ("VISINA_H2", "VISINA_H3"))
        h = np.full(len(shapes), np.nan) if top is None or ground is None else np.asarray(top, float) - np.asarray(ground, float)
        heights.append(np.where(h > 0, h, np.nan))
        polys.append(to_map(shapely.from_wkb(shapes), crs or meta["crs"]))
    return ids, list(ids), np.concatenate(heights), np.concatenate(polys)


def to_map(shapes: np.ndarray, crs) -> np.ndarray:
    shapes = shapely.force_2d(shapes)
    change = Transformer.from_crs(crs, 3794, always_xy=True)
    if change.source_crs != change.target_crs:
        shapes = shapely.transform(shapes, lambda q: np.stack(change.transform(q[:, 0], q[:, 1]), 1))
    w, s, e, n = np.nanmedian(shapely.bounds(shapes), axis=0)
    if w < COUNTRY[0] or s < COUNTRY[1] or e > COUNTRY[2] or n > COUNTRY[3]:
        raise SystemExit(f"The outlines are not in Slovenia ({w:.0f} {s:.0f} {e:.0f} {n:.0f}). Give their coordinate system with --crs.")
    return shapes


def apart(polys, least=LEAST) -> list:
    """Outlines without overlaps, or None where too little is left. The smaller of two keeps the shared part, as it is usually the
    more exact one. Roofer would otherwise model that part twice."""
    polys = np.array(polys, object)
    order = np.argsort(shapely.area(polys), kind="stable")
    rank = np.empty(len(polys), int)
    rank[order] = np.arange(len(polys))
    a, b = shapely.STRtree(polys).query(polys, predicate="intersects")
    smaller = rank[b] < rank[a]
    a, b = a[smaller], b[smaller]
    # Most only touch.
    shared = shapely.area(shapely.intersection(polys[a], polys[b])) > 1e-4
    a, b = a[shared], b[shared]
    by = np.argsort(a, kind="stable")
    a, b = a[by], b[by]
    rest = polys.copy()
    owners, starts = np.unique(a, return_index=True)
    for i, others in zip(owners, np.split(b, starts[1:])):
        rest[i] = shapely.difference(polys[i], shapely.union_all(polys[others]))
    # Whole centimetres: a spike thinner than that is valid here but not once Roofer has simplified it, and one such outline makes
    # Roofer drop its whole square.
    parts, of = shapely.get_parts(shapely.set_precision(rest, 0.01), return_index=True)
    size = np.where(shapely.get_type_id(parts) == 3, shapely.area(parts), 0)
    out = [None] * len(polys)
    for j in np.lexsort((-np.arange(len(parts)), size)):  # the largest piece comes last and stays
        if size[j] >= least:
            out[of[j]] = parts[j]
    return out


def clean(ids, records, heights, shapes) -> dict:
    """One row for each outline that is left, with its square. An id with several outlines becomes id, id~1, id~2, from the largest."""
    bad = ~shapely.is_valid(shapes)
    shapes[bad] = shapely.make_valid(shapes[bad])
    parts, of = shapely.get_parts(shapes, return_index=True)
    parts, again = shapely.get_parts(parts, return_index=True)
    of, size = of[again], shapely.area(parts)
    use = (shapely.get_type_id(parts) == 3) & (size >= LEAST)
    parts, of, size = parts[use], of[use], size[use]
    names = np.array(ids)[of]
    order = np.lexsort((shapely.to_wkb(parts), -size, names))
    parts, of, names = parts[order], of[order], names[order]
    first = np.r_[True, names[1:] != names[:-1]] if len(names) else np.zeros(0, bool)
    number = np.arange(len(names)) - np.maximum.accumulate(np.where(first, np.arange(len(names)), 0))
    left = apart(parts)
    kept = np.array([p is not None for p in left], bool)
    polys, of = np.array(left, object)[kept], of[kept]
    middle = shapely.centroid(polys)
    return {"id": [n if k == 0 else f"{n}~{k}" for n, k in zip(names[kept].tolist(), number[kept].tolist())],
            "record": [records[i] for i in of], "height": [None if np.isnan(h) else float(h) for h in heights[of]],
            "square": [square_at(x, y) for x, y in zip(shapely.get_x(middle), shapely.get_y(middle))], "poly": polys}
