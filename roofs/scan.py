"""Fetches only the parts of a scan square that lie around buildings, from Flai's open copy of the national scan. A file put in
data/scan by hand comes before that copy.

The files are COPC: the points are cut into cubes, and an index says where in the file each cube is. A cube of a finer level
adds points to the coarser one around it, so all levels that touch a building are needed."""
import http.client
import io
import re
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import laspy
import lazrs
import numpy as np

from .places import SCANS

BUCKET = "https://open-lidar-data.s3.eu-central-1.amazonaws.com"
# The first that has a square is used. The last one is ten years older and thinner, and fills the tenth of the country that the
# copy of the new scan lacks.
OLD = "LSS_2011-2015"
SURVEYS = ("CLSS_2025", "CLSS_2024", "CLSS_2023", "CLSS_2023_extension", OLD)
GROUND, BUILDING = 2, 6
JOIN = 200_000  # bytes: a gap this small costs less than another request
PART = 4_000_000
SAMPLE = 5.0  # metres between points of the thin sample


@dataclass(frozen=True)
class Cube:
    west: float
    south: float
    width: float
    offset: int
    size: int
    points: int


class Cloud:
    """Points of a square with their classes. They stay in pieces and as the whole numbers of the scan file, and are turned into metres
    one piece at a time: a dense square has over 25 million points, and must fit in 2 GB several times over."""

    def __init__(self, header):
        self.scales, self.offsets, self.parts = header.scales, header.offsets, []

    def __len__(self):
        return sum(len(c) for _, c in self.parts)

    def pieces(self):
        for whole, cls in self.parts:
            yield whole * self.scales + self.offsets, cls


class Remote:
    """A file read in parts, with the bytes fetched so far."""

    def __init__(self, url: str, size: int):
        self.url, self.size, self.fetched = url, size, 0

    def read(self, start: int, size: int) -> bytes:
        for attempt in range(6):
            try:
                asked = urllib.request.Request(self.url, headers={"Range": f"bytes={start}-{start + size - 1}"})
                with urllib.request.urlopen(asked, timeout=60) as r:
                    data = r.read()
                if len(data) == size:
                    self.fetched += size
                    return data
                problem = f"got {len(data)} bytes"
            except (OSError, http.client.HTTPException) as e:
                problem = e
            if attempt < 5:
                time.sleep(2 ** attempt)
        raise OSError(f"{self.url}: could not read {size} bytes at {start}: {problem}")


def listing() -> dict[str, list]:
    """Which file of the open copy to use for each square: {square: [survey, name, bytes]}."""
    def of(survey: str):
        out, more = {}, {}
        while True:
            query = {"list-type": "2", "prefix": f"data/SI/GURS/{survey}/copc/", **more}
            with urllib.request.urlopen(f"{BUCKET}/?{urllib.parse.urlencode(query)}", timeout=60) as r:
                page = r.read().decode()
            for name, size in re.findall(r"<Key>([^<]+)</Key>.*?<Size>(\d+)</Size>", page, re.S):
                if m := re.search(r"_(\d+_\d+)\.copc\.laz$", name):
                    out[m[1]] = [survey, name, int(size)]
            if not (m := re.search(r"<NextContinuationToken>([^<]+)<", page)):
                return out
            more = {"continuation-token": m[1].replace("&amp;", "&")}

    with ThreadPoolExecutor(len(SURVEYS)) as pool:
        found = list(pool.map(of, SURVEYS))
    out = {}
    for f in reversed(found):
        out |= f
    return dict(sorted(out.items()))


def by_hand(square: str) -> Path | None:
    return next((f for f in sorted(SCANS.glob(f"*{square}*.la[sz]")) if re.search(rf"(?<!\d){square}(?!\d)", f.name)), None)


def cubes(remote: Remote, head: bytes) -> list[Cube]:
    x, y, _, half, _, start, size = struct.unpack("<5d2Q", head[429:485])
    out, pages = [], [(start, size)]
    while pages:
        page = remote.read(*pages.pop())
        for i in range(0, len(page), 32):
            level, i_x, i_y, _, offset, length, points = struct.unpack("<4iQ2i", page[i:i + 32])
            if points == -1:
                pages.append((offset, length))
            elif points > 0:
                width = 2 * half / 2**level
                out.append(Cube(x - half + i_x * width, y - half + i_y * width, width, offset, length, points))
    return out


def touching(all_cubes: list[Cube], boxes: np.ndarray) -> list[Cube]:
    """The cubes that touch any of the boxes (west, south, east, north)."""
    return [c for c in all_cubes if ((boxes[:, 2] >= c.west) & (boxes[:, 0] <= c.west + c.width)
                                     & (boxes[:, 3] >= c.south) & (boxes[:, 1] <= c.south + c.width)).any()]


def runs(chosen: list[Cube]) -> list[list[Cube]]:
    """Cubes that lie next to each other in the file, to be fetched together."""
    out = []
    for c in sorted(chosen, key=lambda c: c.offset):
        last = out[-1][-1] if out else None
        if last and c.offset - (last.offset + last.size) <= JOIN and c.offset + c.size - out[-1][0].offset <= PART:
            out[-1].append(c)
        else:
            out.append([c])
    return out


def in_boxes(x: np.ndarray, y: np.ndarray, boxes: np.ndarray, corner, cell=1.0) -> np.ndarray:
    """Which points lie in any of the boxes, to within a cell."""
    size = int(1000 / cell) + 2
    mask = np.zeros((size, size), bool)
    b = np.clip(np.floor((boxes - [*corner, *corner]) / cell).astype(int) + 1, 0, size - 1)
    for x0, y0, x1, y1 in b:
        mask[y0:y1 + 1, x0:x1 + 1] = True
    c = np.clip(np.floor((x - corner[0]) / cell).astype(int) + 1, 0, size - 1)
    r = np.clip(np.floor((y - corner[1]) / cell).astype(int) + 1, 0, size - 1)
    return mask[r, c]


def thin(xyz: np.ndarray) -> np.ndarray:
    """One point in each cell of a coarse grid."""
    _, first = np.unique(np.floor(xyz[:, :2] / SAMPLE).astype(int), axis=0, return_index=True)
    return xyz[np.sort(first)]


class CopcFile:
    """A file of the open copy: its header and the list of its cubes. The points are read cube by cube."""

    def __init__(self, source: list):
        self.survey, name, self.size = source
        self.remote = Remote(f"{BUCKET}/{urllib.parse.quote(name)}", self.size)
        head = self.remote.read(0, 589)
        head += self.remote.read(589, struct.unpack("<I", head[96:100])[0] - 589)
        self.header = laspy.LasHeader.read_from(io.BytesIO(head), read_evlrs=False)
        self.packed = self.header.vlrs.get("LasZipVlr")[0].record_data
        self.cubes = cubes(self.remote, head)

    def points(self, run: list[Cube]):
        """All points of cubes that lie next to each other in the file."""
        data = self.remote.read(run[0].offset, run[-1].offset + run[-1].size - run[0].offset)
        body = b"".join(data[c.offset - run[0].offset:][:c.size] for c in run)
        raw = np.zeros(sum(c.points for c in run) * self.header.point_format.size, np.uint8)
        lazrs.decompress_points_with_chunk_table(body, self.packed, raw, [(c.points, c.size) for c in run])
        return laspy.PackedPointRecord.from_buffer(raw, self.header.point_format)


def coarse(all_cubes: list[Cube], levels: int) -> list[Cube]:
    """The cubes of the first levels, which are a thinned scan of the whole square."""
    widest = max(c.width for c in all_cubes)
    return [c for c in all_cubes if c.width > widest / 2**levels * 1.01]


def fetch(square: str, source: list | None, boxes: np.ndarray, corner, workers=8):
    """The cloud of ground and building points in the boxes, a thin sample of the building points of the whole square, which shows
    buildings that have no outline, and numbers about the fetch. None if there is no scan of the square."""
    if path := by_hand(square):
        return read_local(path, boxes, corner)
    if not source:
        return None
    file = CopcFile(source)
    cloud = Cloud(file.header)

    def load(run: list[Cube]):
        return around(cloud, *useful(file.points(run)), boxes, corner)

    with ThreadPoolExecutor(workers) as pool:
        cloud.parts = list(pool.map(load, runs(touching(file.cubes, boxes))))
    # The coarsest cube covers everything.
    whole, kind = useful(file.points(coarse(file.cubes, 1)))
    sample = whole[kind == BUILDING] * cloud.scales + cloud.offsets
    return cloud, thin(sample), {"survey": file.survey, "file_bytes": file.size, "fetched_bytes": file.remote.fetched, "points": len(cloud)}


def read_local(path: Path, boxes: np.ndarray, corner):
    sample = []
    with laspy.open(path) as f:
        cloud = Cloud(f.header)
        for p in f.chunk_iterator(2_000_000):
            whole, cls = useful(p)
            cloud.parts.append(around(cloud, whole, cls, boxes, corner))
            sample.append(thin(whole[cls == BUILDING] * cloud.scales + cloud.offsets))
    return cloud, thin(np.concatenate(sample)), {"survey": f"file {path.name}", "file_bytes": path.stat().st_size, "fetched_bytes": 0, "points": len(cloud)}


def useful(p) -> tuple[np.ndarray, np.ndarray]:
    """Ground and building points, in the whole numbers of the file, and their classes."""
    cls = np.asarray(p["classification"])
    keep = (cls == GROUND) | (cls == BUILDING)
    return np.stack([np.asarray(p[a])[keep] for a in "XYZ"], 1), cls[keep]


def around(cloud: Cloud, whole, cls, boxes, corner):
    x, y = (whole[:, i] * cloud.scales[i] + cloud.offsets[i] for i in (0, 1))
    near = in_boxes(x, y, boxes, corner)
    return whole[near], cls[near]


def write(path, cloud: Cloud):
    header = laspy.LasHeader(point_format=6, version="1.4")
    lowest = [xyz.min(0) for xyz, _ in cloud.pieces() if len(xyz)]
    header.scales, header.offsets = np.array([0.001] * 3), np.floor(np.min(lowest, 0)) if lowest else np.zeros(3)
    with laspy.open(str(path), mode="w", header=header) as f:
        for xyz, cls in cloud.pieces():
            points = laspy.ScaleAwarePointRecord.zeros(len(xyz), header=header)
            points.x, points.y, points.z = xyz.T
            points.classification = cls
            points.return_number[:] = 1
            points.number_of_returns[:] = 1
            f.write_points(points)
