"""Names of squares and chunks, and where things are kept.

A square is 1 km wide and named by its south-west corner in kilometres, D96/TM (EPSG:3794), as the national scan does: 450_122.
A chunk is 5 km wide and holds 25 squares: E450N120. It is the piece of work that is done, copied or repeated as a whole."""
import os
from pathlib import Path

HERE = Path(__file__).parent.parent
DATA = Path(os.environ.get("ROOFS_DATA", HERE / "data"))
SOURCES, PLAN, SCANS = DATA / "outlines", DATA / "plan", DATA / "scan"
WORK, RESULTS, FAILED, DIST = DATA / "work", DATA / "results", DATA / "failed", DATA / "dist"
ROOFER = Path(os.environ.get("ROOFER", DATA / "tools/roofer"))

CHUNK = 5  # km
TREES = "-trees"  # after the name of a chunk: its trees, which are done apart from its buildings


def corner(square: str) -> tuple[int, int]:
    e, n = square.split("_")
    return int(e) * 1000, int(n) * 1000


def square_at(x: float, y: float) -> str:
    return f"{int(x // 1000)}_{int(y // 1000)}"


def chunk_name(e: int, n: int) -> str:
    """The chunk of a square whose corner is at these kilometres."""
    return f"E{e // CHUNK * CHUNK}N{n // CHUNK * CHUNK}"


def chunk_corner(chunk: str) -> tuple[int, int]:
    e, n = chunk[1:].removesuffix(TREES).split("N")
    return int(e) * 1000, int(n) * 1000


def write_whole(path: Path, data: bytes | str):
    """Writes a file so that it is either complete or not there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(data.encode() if isinstance(data, str) else data)
    part.replace(path)
