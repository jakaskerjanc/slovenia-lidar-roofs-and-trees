"""Building outlines and recorded heights from EUBUCCO, for the trial only (see the design about its licence)."""
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from pyproj import Transformer

from .places import corner, square_at

FILES = Path(__file__).parent.parent / "data/outlines"
COLUMNS = ["id", "geometry_source", "geometry_source_id", "height", "height_source", "geometry"]


@dataclass(frozen=True)
class Building:
    id: str
    poly: shapely.Polygon
    square: str
    height: float | None  # recorded by the state, not guessed
    record: str | None    # the state's number of the building


def apart(polys: list, least=4.0) -> list:
    """Outlines without overlaps, or None where too little is left. The smaller of two keeps the shared part, as it is usually the
    more exact one. Roofer would otherwise model that part twice."""
    out = list(polys)
    order = np.argsort([p.area for p in polys], kind="stable")
    rank = np.empty(len(polys), int)
    rank[order] = np.arange(len(polys))
    tree = shapely.STRtree(polys)
    for i in order[::-1]:
        others = [polys[j] for j in tree.query(polys[i], predicate="intersects") if rank[j] < rank[i]]
        rest = shapely.difference(polys[i], shapely.union_all(others)) if others else polys[i]
        # Whole centimetres: a spike thinner than that is valid here but not once Roofer has simplified it, and one such outline
        # makes Roofer drop its whole square.
        pieces = [p for p in shapely.get_parts(shapely.set_precision(rest, 0.01)) if p.geom_type == "Polygon"]
        best = max(pieces, key=lambda p: p.area, default=None)
        out[i] = best if best is not None and best.area >= least else None
    return out


def load(squares: list[str], margin=100.0) -> tuple[list[Building], list]:
    """The buildings whose middle lies in one of the squares, and all outlines in and around them."""
    back = Transformer.from_crs(3035, 3794, always_xy=True)
    there = Transformer.from_crs(3794, 3035, always_xy=True)
    c = np.array([corner(s) for s in squares])
    xs, ys = [c[:, 0].min() - margin, c[:, 0].max() + 1000 + margin], [c[:, 1].min() - margin, c[:, 1].max() + 1000 + margin]
    px, py = there.transform([xs[0], xs[0], xs[1], xs[1]], [ys[0], ys[1], ys[0], ys[1]])
    rows = []
    for f in sorted(FILES.glob("*.parquet")):
        near = (pc.field("bbox", "xmax") > min(px)) & (pc.field("bbox", "xmin") < max(px)) & (pc.field("bbox", "ymax") > min(py)) & (pc.field("bbox", "ymin") < max(py))
        rows += pq.read_table(f, columns=COLUMNS, filters=near).to_pylist()
    rows.sort(key=lambda r: r["id"])
    polys, kept = [], []
    for r in rows:
        g = shapely.make_valid(shapely.from_wkb(r["geometry"]))
        for i, part in enumerate(sorted((p for p in shapely.get_parts(shapely.get_parts(g)) if p.geom_type == "Polygon"), key=lambda p: -p.area)):
            p = shapely.transform(shapely.force_2d(part), lambda q: np.stack(back.transform(q[:, 0], q[:, 1]), 1))
            if p.area >= 4:
                polys.append(p)
                kept.append((r, i))
    out, every = [], []
    for (r, i), p in zip(kept, apart(polys)):
        if p is None:
            continue
        every.append(p)
        home, state = square_at(p.centroid.x, p.centroid.y), r["height_source"] == "gov-slovenia"
        if home in squares:
            out.append(Building(r["id"] + (f"~{i}" if i else ""), p, home, float(r["height"]) if state and r["height"] is not None else None,
                                r["geometry_source_id"] if r["geometry_source"] == "gov-slovenia" else None))
    return out, every


def write(path: Path, buildings: list[Building]):
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"eid": b.id}, "geometry": shapely.geometry.mapping(b.poly)} for b in buildings]}))
