"""Cuts the country into chunks: outlines for each, and which scan file each square comes from. Made once, then copied along."""
import hashlib
import json
from collections import Counter
from dataclasses import dataclass

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from . import outlines, scan
from .places import CHUNK, PLAN, SOURCES, chunk_corner, chunk_name, corner, write_whole

NEAR = 100.0  # metres around a chunk from which outlines are kept too, only to tell that points there belong to a building
MARGIN = 10.0  # metres of ground around a building


@dataclass(frozen=True)
class Building:
    id: str
    poly: shapely.Polygon
    square: str
    height: float | None  # recorded by the state, not guessed
    record: str | None    # the state's number of the building


def boxes_of(polys) -> np.ndarray:
    return shapely.bounds(np.array(polys, object)).reshape(-1, 4) + [-MARGIN, -MARGIN, MARGIN, MARGIN]


def download(count: int) -> float:
    """Which share of a scan file a square with so many buildings needs, as measured in the trial."""
    return float(np.interp(np.log(count), np.log([1, 10, 25, 75, 130, 300, 700, 1100]), [0.03, 0.07, 0.12, 0.42, 0.52, 0.6, 0.9, 0.98]))


def seen(polys) -> dict[str, int]:
    """How many buildings need each square, those just over its edge included."""
    b = np.floor(boxes_of(polys) / 1000).astype(int)
    of = {(i, x, y) for i, (w, s, e, n) in enumerate(b.tolist()) for x in (w, e) for y in (s, n)}
    return Counter(f"{x}_{y}" for _, x, y in of)


def prepare(source: str, crs=None):
    if source == "eubucco":
        files = [SOURCES / n for n in outlines.EUBUCCO]
        read = outlines.from_eubucco
    else:
        files = sorted(p for p in (SOURCES / "gurs").glob("*") if p.suffix.lower() in (".gpkg", ".shp", ".geojson", ".gml", ".fgb", ".zip"))
        read = lambda f: outlines.from_gurs(f, crs)
    if not files or not all(f.exists() for f in files):
        raise SystemExit(f"No outlines. For eubucco run `get` first; for gurs put the file in {SOURCES / 'gurs'}.")
    if (PLAN / "plan.json").exists():
        raise SystemExit(f"There is a plan already. Move {PLAN} away to make another.")
    print("reading outlines", flush=True)
    rows = outlines.clean(*read(files))
    print(f"{len(rows['id'])} outlines; reading the list of scan files", flush=True)
    squares = scan.listing()
    write(rows, source, squares)


def write(rows: dict, source: str, squares: dict):
    polys, home = rows["poly"], np.array([chunk_name(*(v // 1000 for v in corner(s))) for s in rows["square"]])
    names = sorted(set(home.tolist()), key=chunk_corner)
    size = CHUNK * 1000
    area = np.array([[x - NEAR, y - NEAR, x + size + NEAR, y + size + NEAR] for x, y in map(chunk_corner, names)])
    which, near = shapely.STRtree(polys).query(shapely.box(*area.T))
    record, height, square, wkb = np.array(rows["record"], object), np.array(rows["height"], object), np.array(rows["square"]), np.array(shapely.to_wkb(polys), object)
    ids, chunks = np.array(rows["id"], object), {}
    for i, name in enumerate(names):
        at = np.sort(near[which == i])
        own, other = at[home[at] == name], at[home[at] != name]
        pick = np.r_[own, other]
        table = pa.table({"id": ids[pick].tolist(), "record": pa.array(record[pick].tolist(), pa.string()), "height": pa.array(height[pick].tolist(), pa.float64()),
                          "square": square[pick].tolist(), "own": (np.arange(len(pick)) < len(own)).tolist(), "geometry": pa.array(wkb[pick].tolist(), pa.binary())})
        (PLAN / "chunks").mkdir(parents=True, exist_ok=True)
        pq.write_table(table, PLAN / "chunks" / f"{name}.parquet")
        mark = hashlib.sha256()
        for j in own:
            mark.update(ids[j].encode() + wkb[j])
        count = dict(zip(*(v.tolist() for v in np.unique(square[own], return_counts=True))))
        chunks[name] = {"buildings": len(own), "squares": len(count), "outlines": mark.hexdigest()[:16],
                        "old_scan": sum(squares.get(s, [None])[0] == scan.OLD for s in count), "no_scan": sum(s not in squares for s in count),
                        "download_MB": round(sum(squares[s][2] * download(n) for s, n in seen(polys[own]).items() if s in squares) / 1e6)}
    write_whole(PLAN / "scan.json", json.dumps(squares, separators=(",", ":")))
    write_whole(PLAN / "plan.json", json.dumps({"source": source, "licence": outlines.LICENCES[source], "chunks": chunks}, indent=1))
    print(f"{len(chunks)} chunks, {sum(c['buildings'] for c in chunks.values())} buildings, about {sum(c['download_MB'] for c in chunks.values()) / 1e6:.1f} TB to download")


def plan() -> dict:
    if not (PLAN / "plan.json").exists():
        raise SystemExit(f"There is no plan in {PLAN}. Run `prepare`, or copy the folder from another machine.")
    return json.loads((PLAN / "plan.json").read_text())


def load(chunk: str) -> tuple[list[Building], np.ndarray]:
    """The buildings of a chunk, and all outlines in and around it."""
    t = pq.read_table(PLAN / "chunks" / f"{chunk}.parquet").to_pydict()
    polys = shapely.from_wkb(np.array(t["geometry"], object))
    return [Building(i, p, s, h, r) for i, p, s, h, r, own in zip(t["id"], polys, t["square"], t["height"], t["record"], t["own"]) if own], polys
