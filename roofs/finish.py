"""Puts the results of all chunks together: Sightline's files of roofs and of trees, one table of all buildings, and the CityJSON of all chunks."""
import gzip
import json
import multiprocessing
import os
import shutil
import tarfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pyarrow.parquet as pq

from . import pack, trees
from .places import DIST, RESULTS, write_whole
from .plan import plan
from .run import result


SCAN = "Geodetska uprava Republike Slovenije, CLSS 2023-2025 and LSS 2011-2015, CC BY 4.0, copy by Flai"


def encode(job) -> int:
    path, out = job
    tile = tuple(map(int, path.stem.split("-")))
    data = pack.encode(tile, [json.loads(line) for line in path.read_text().splitlines()])
    (out / f"{path.stem}.bin").write_bytes(data)
    return len(data)


def merge(job) -> int:
    files, out = job
    data = trees.merge(files)
    out.write_bytes(data)
    return len(data)


def plant(new: Path, jobs: int) -> dict:
    """The files of trees, put together where a map tile lies in several chunks, and what there is to say about them."""
    every = trees.chunks()
    done = {c: r for c in every if (r := result(c))}
    parts = defaultdict(list)
    for c in done:
        for f in sorted((RESULTS / c).glob("*.bin")):
            parts[f.name].append(f)
    (new / "trees").mkdir()
    with ProcessPoolExecutor(jobs, multiprocessing.get_context("spawn")) as pool:
        size = sum(pool.map(merge, [(files, new / "trees" / name) for name, files in parts.items()], chunksize=20))
    count = sum(r["trees"] for r in done.values())
    print(f"{new.with_name(DIST.name) / 'trees'}: {len(done)} of {len(every)} chunks, {count} trees, {len(parts)} files of {size / 1e6:.1f} MB")
    return {"count": count, "chunks": sorted(done), "chunks_missing": [c for c in every if c not in done], "scan": SCAN}


def finish(jobs: int):
    about = plan()
    done = [c for c in about["chunks"] if result(c)]
    if not done:
        raise SystemExit("There are no results yet.")
    new = DIST.with_name(DIST.name + ".part")
    shutil.rmtree(new, ignore_errors=True)
    (new / "sightline").mkdir(parents=True)
    (new / "tiles").mkdir()
    counts, table = Counter(), None
    with tarfile.open(new / "cityjson.tar", "w") as tar:
        for c in done:
            # By way of the disk, as the whole country does not fit in memory.
            tiles = defaultdict(list)
            for building in json.loads(gzip.decompress((RESULTS / c / "sightline.json.gz").read_bytes())):
                for tile, b in pack.tiles_of(building):
                    tiles[tile].append(json.dumps(b, separators=(",", ":")) + "\n")
            for (x, y), lines in tiles.items():
                with (new / "tiles" / f"{x}-{y}.jsonl").open("a") as f:
                    f.writelines(lines)
            rows = pq.read_table(RESULTS / c / "buildings.parquet")
            table = table or pq.ParquetWriter(new / "buildings.parquet", rows.schema)
            table.write_table(rows)
            counts.update(result(c)["status"])
            tar.add(RESULTS / c / "models.city.jsonl.gz", f"{c}.city.jsonl.gz")
    table.close()
    files = sorted((new / "tiles").iterdir())
    with ProcessPoolExecutor(jobs, multiprocessing.get_context("spawn")) as pool:
        size = sum(pool.map(encode, [(f, new / "sightline") for f in files], chunksize=20))
    shutil.rmtree(new / "tiles")
    write_whole(new / "about.json", json.dumps({
        "chunks": len(done), "chunks_missing": [c for c in about["chunks"] if c not in done], "buildings": dict(counts),
        "scan": SCAN, "outlines": about["licence"], "trees": plant(new, jobs)}, indent=1))
    shutil.rmtree(DIST, ignore_errors=True)
    os.rename(new, DIST)
    print(f"{DIST}: {len(done)} of {len(about['chunks'])} chunks, {counts['measured'] + counts['uncertain']} models, {len(files)} Sightline files of {size / 1e6:.1f} MB")
    if about["source"] == "eubucco":
        print("Made with EUBUCCO's outlines: whoever publishes this must share it under the same licence (ODbL).")
