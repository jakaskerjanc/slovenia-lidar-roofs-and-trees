"""Fetches only the parts of a scan square that lie around buildings, from Flai's open copy of the national scan.

The files are COPC: the points are cut into cubes, and an index says where in the file each cube is. A cube of a finer level
adds points to the coarser one around it, so all levels that touch a building are needed."""
import io
import struct
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import laspy
import lazrs
import numpy as np

BUCKET = "https://open-lidar-data.s3.eu-central-1.amazonaws.com/data/SI/GURS"
SURVEYS = ("CLSS_2023", "CLSS_2024", "CLSS_2025", "CLSS_2023_extension")
GROUND, BUILDING = 2, 6
JOIN = 200_000  # bytes: a gap this small costs less than another request
PART = 4_000_000


@dataclass(frozen=True)
class Cube:
    west: float
    south: float
    width: float
    offset: int
    size: int
    points: int


class Missing(Exception):
    pass


class Remote:
    """A file read in parts, with the bytes fetched so far."""

    def __init__(self, url: str):
        self.url, self.fetched = url, 0
        self.size = int(self._open(method="HEAD").headers["Content-Length"])

    def _open(self, method="GET", headers={}):
        for attempt in range(6):
            try:
                return urllib.request.urlopen(urllib.request.Request(self.url, method=method, headers=headers), timeout=60)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise Missing(self.url)
                if attempt == 5:
                    raise
            except OSError:
                if attempt == 5:
                    raise
            time.sleep(2 ** attempt)

    def read(self, start: int, size: int) -> bytes:
        for attempt in range(6):
            try:
                with self._open(headers={"Range": f"bytes={start}-{start + size - 1}"}) as r:
                    data = r.read()
                if len(data) == size:
                    self.fetched += size
                    return data
            except OSError:
                pass
            time.sleep(2 ** attempt)
        raise OSError(f"{self.url}: could not read {size} bytes at {start}")


def find(square: str) -> Remote:
    for survey in SURVEYS:
        try:
            return Remote(f"{BUCKET}/{survey}/copc/GKOT_{square}.copc.laz")
        except Missing:
            pass
    raise Missing(square)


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


def fetch(square: str, boxes: np.ndarray, corner, workers=8):
    """Ground and building points in the boxes, their classes, a thin sample of the building points of the whole square, and numbers
    about the fetch. The sample is the coarsest cube, which covers everything: it shows buildings that have no outline."""
    remote = find(square)
    head = remote.read(0, 589)
    head += remote.read(589, struct.unpack("<I", head[96:100])[0] - 589)
    header = laspy.LasHeader.read_from(io.BytesIO(head), read_evlrs=False)
    packed = header.vlrs.get("LasZipVlr")[0].record_data
    every = cubes(remote, head)
    chosen = touching(every, boxes)

    def points(run: list[Cube]):
        data = remote.read(run[0].offset, run[-1].offset + run[-1].size - run[0].offset)
        body = b"".join(data[c.offset - run[0].offset:][:c.size] for c in run)
        raw = np.zeros(sum(c.points for c in run) * header.point_format.size, np.uint8)
        lazrs.decompress_points_with_chunk_table(body, packed, raw, [(c.points, c.size) for c in run])
        p = laspy.PackedPointRecord.from_buffer(raw, header.point_format)
        cls = np.asarray(p["classification"])
        keep = (cls == GROUND) | (cls == BUILDING)
        return np.stack([np.asarray(p[a])[keep] * header.scales[i] + header.offsets[i] for i, a in enumerate("XYZ")], 1), cls[keep]

    def load(run: list[Cube]):
        xyz, cls = points(run)
        near = in_boxes(xyz[:, 0], xyz[:, 1], boxes, corner)
        return xyz[near], cls[near]

    with ThreadPoolExecutor(workers) as pool:
        parts = list(pool.map(load, runs(chosen)))
    whole, kind = points([max(every, key=lambda c: c.width)])
    xyz = np.concatenate([p for p, _ in parts]) if parts else np.zeros((0, 3))
    cls = np.concatenate([c for _, c in parts]) if parts else np.zeros(0, np.uint8)
    return xyz, cls, whole[kind == BUILDING], {"file_bytes": remote.size, "fetched_bytes": remote.fetched, "points": len(xyz), "survey": remote.url.split("/")[-3]}


def write(path, xyz: np.ndarray, cls: np.ndarray):
    header = laspy.LasHeader(point_format=6, version="1.4")
    header.scales, header.offsets = [0.001] * 3, np.floor(xyz.min(0)) if len(xyz) else [0, 0, 0]
    las = laspy.LasData(header)
    las.x, las.y, las.z = xyz.T
    las.classification = cls
    las.return_number[:] = 1
    las.number_of_returns[:] = 1
    las.write(str(path))
