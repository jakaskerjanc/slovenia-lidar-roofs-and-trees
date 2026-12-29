import gzip
import json
import shutil
import subprocess

import numpy as np
import pytest

from roofs import page, trees


def area(points, numbers):
    t = np.array(points, float)[np.array(numbers).reshape(-1, 3)]
    return np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() / 2


def test_faces_keep_their_size():
    wall = [[0, 0, 0], [4, 0, 0], [4, 0, 3], [0, 0, 3]]
    assert area(wall, page.triangles(wall, [[0, 1, 2, 3]])) == 12
    dented = [[0, 0, 5], [4, 0, 5], [1, 1, 5], [0, 4, 5]]
    assert area(dented, page.triangles(dented, [[0, 1, 2, 3]])) == 4
    holed = [[x, y, x] for x, y in ((0, 0), (4, 0), (4, 4), (0, 4), (1, 1), (1, 3), (3, 3), (3, 1))]
    assert np.isclose(area(holed, page.triangles(holed, [[0, 1, 2, 3], [4, 5, 6, 7]])), 12 * 2 ** 0.5)


def test_a_square_can_be_read_back():
    lon, lat = page.TO_MAP.transform(np.array([460500, 460510, 460510.0]), np.array([100500, 100500, 100520.0]))
    row = dict.fromkeys(page.COLUMNS) | {"id": "a", "ground": 300.0}
    shape = [np.array([0, 1, 2]), np.empty(0, int), np.array([0, 1])]
    data, about = page.pack_square("460_100", [(row, np.column_stack([lon, lat, [300, 305, 310]]), shape)] * 2)
    data = gzip.decompress(data)
    start = 4 + int.from_bytes(data[:4], "little")
    head = json.loads(data[4:start])
    corners = np.frombuffer(data[start:start + head["corners"] * 8], "<i2").reshape(-1, 4)
    assert about["models"] == 2 and head["corners"] == 6 and start % 4 == 0
    assert corners[:, 3].tolist() == [0, 0, 0, 1, 1, 1] and corners[:3, 2].tolist() == [0, 100, 200]
    # The national grid is turned a little against the map, but lengths hold.
    assert np.allclose(np.linalg.norm(np.diff(corners[:3, :2] * page.STEP, axis=0), axis=1), [10, 20], atol=0.1)
    assert np.frombuffer(data[start + 48:], "<u4").tolist() == [0, 1, 2, 3, 4, 5, 0, 1, 3, 4]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_the_viewer_reads_trees_as_they_were_written():
    luck = np.random.default_rng(1)
    rows = np.column_stack([luck.integers(0, top, 3000) for top in (4096, 4096, 3000, 101, 120, 17, 7)])
    script = """import { readTrees } from './site/trees.js';
        const { trees, ends } = readTrees(new Uint8Array(await new Response(process.stdin).arrayBuffer()).buffer);
        console.log(JSON.stringify([Buffer.from(trees).toString('hex'), ends]));"""
    out = subprocess.run(["node", "--input-type=module", "-e", script], input=gzip.decompress(trees.encode(rows)), capture_output=True, cwd=page.HERE, check=True)
    data, ends = json.loads(out.stdout)
    read = np.frombuffer(bytes.fromhex(data), np.dtype([("at", "<u2", 2), ("crown", "u1", 3), ("", "u1")]))
    assert sorted(map(tuple, np.column_stack([read["at"], read["crown"]]).tolist())) == sorted(map(tuple, rows[:, [0, 1, 3, 4, 5]].tolist()))
    # In groups of a fifth of the tile each way.
    group = read["at"][:, 1] * 5 // 4096 * 5 + read["at"][:, 0] * 5 // 4096
    assert (np.diff(group.astype(int)) >= 0).all() and ends == np.cumsum(np.bincount(group, minlength=25)).tolist()


def test_trees_of_a_tile_in_two_chunks_come_together(tmp_path, monkeypatch):
    monkeypatch.setattr(trees, "RESULTS", tmp_path)
    for i, c in enumerate(("E460N100-trees", "E465N100-trees")):
        (tmp_path / c).mkdir()
        (tmp_path / c / "8850-5800.bin").write_bytes(trees.encode([[i, 5, 600, 20, 8, 1, 2]]))
    assert trees.write_tiles(["E460N100-trees", "E465N100-trees"], tmp_path / "out", 1)[0] == 1
    assert trees.decode((tmp_path / "out/8850-5800.bin").read_bytes())[:, 0].tolist() == [0, 1]
