import json
from types import SimpleNamespace

import numpy as np
import pytest

from roofs import scan, trees
from roofs.trees import LAYERS, MARGIN, clean, decode, encode, find, shape


def wood(*planted, size=60, ground=300.0):
    """Grids with trees given by x, y, height, radius and start of the crown."""
    rows, cols = np.mgrid[:size, :size] + 0.5
    tall, layers = np.zeros((size, size)), np.zeros((LAYERS, size, size), np.uint8)
    for x, y, height, radius, start in planted:
        one = shape((rows - y)**2 + (cols - x)**2, height, radius, start)
        tall = np.maximum(tall, one)
        for r, c in np.argwhere(one):
            layers[int(start // 2):int(one[r, c] // 2) + 1, r, c] += 1
    return np.full((size, size), ground), tall, layers


def test_a_tree_alone_is_found_as_it_is():
    [(x, y, ground, height, radius, start, error)] = find(*wood((30.5, 25.5, 18, 5, 6)))
    assert abs(x - 30.5) < 0.5 and abs(y - 25.5) < 0.5 and ground == 300
    assert abs(height - 18) < 0.5 and 4.5 <= radius <= 6.2 and abs(start - 6) <= 2 and error >= trees.LEAST_ERROR


def test_two_trees_that_touch_are_two():
    found = find(*wood((20.5, 30.5, 18, 5, 6), (29.5, 30.5, 14, 5, 5)))
    assert sorted(found[:, 3].round().tolist()) == [14, 18]


def test_a_building_is_no_tree_and_the_tree_beside_it_keeps_its_height():
    ground, tall, layers = wood((30.5, 30.5, 16, 5, 5))
    built = np.zeros_like(tall, bool)
    built[:, 33:] = True
    left = clean(tall, built)
    assert not left[:, 33:].any()
    [(_, _, _, height, *_)] = find(ground, left, layers)
    assert abs(height - 16) < 0.5


def test_bushes_and_birds_are_left_out():
    tall = np.zeros((40, 40))
    tall[5:12, 5:12], tall[25, 25] = 2.5, 80
    assert not clean(tall, np.zeros_like(tall, bool)).any()
    assert len(find(np.zeros((40, 40)), np.zeros((40, 40)), np.zeros((LAYERS, 40, 40), np.uint8))) == 0


def test_fewer_trees_stand_deep_in_a_wood_than_at_its_edge():
    heights = np.random.default_rng(1).uniform(12, 20, (30, 30))
    ground, tall, layers = wood(*[(4 * c + 2.5, 4 * r + 2.5, heights[r, c], 2.6, 6) for r in range(30) for c in range(30)], size=160)
    found, inside = find(ground, tall, layers), trees.deep(tall)
    there = inside[found[:, 1].astype(int), found[:, 0].astype(int)]
    assert there.any() and there.sum() / inside.sum() < 0.7 * (~there).sum() / ((tall > 0) & ~inside).sum()


def test_trees_go_to_the_map_tile_they_stand_in():
    # Prešeren Square, from the map.
    [(tile, rows)] = trees.on_tiles(np.array([[461782.0, 101167.0, 295.0, 12.0, 4.0, 3.9, 2.1]])).items()
    assert tile == (8852, 5825) and tile in trees.tiles_under("461_101")
    assert rows[0, 2:].tolist() == [590, 24, 16, 2, 3] and (0 <= rows[0, :2]).all() and (rows[0, :2] < trees.STEPS).all()


def test_a_file_holds_what_was_put_in(tmp_path):
    rows = np.array([[4000, 40, 590, 36, 21, 3, 2], [12, 2250, 621, 6, 5, 0, 3], [500, 2270, 578, 60, 200, 14, 6], [4095, 4095, -3, 6, 5, 0, 2]])
    same = lambda a, b: sorted(a.tolist()) == sorted(b.tolist())
    assert same(decode(encode(rows)), rows) and len(decode(encode(np.zeros((0, 7))))) == 0
    (tmp_path / "a").write_bytes(encode(rows[:1])), (tmp_path / "b").write_bytes(encode(rows[1:]))
    assert same(decode(trees.merge([tmp_path / "a", tmp_path / "b"])), rows)
    many = np.random.default_rng(1).integers(0, [4096, 4096, 5000, 100, 40, 20, 7], (5000, 7))
    assert same(decode(encode(many)), many)


@pytest.fixture
def country(tmp_path, monkeypatch):
    """Two squares side by side, in two chunks: a tree on their common edge, its middle 0.3 m into the eastern one, and one far from it."""
    for name in ("PLAN", "WORK", "RESULTS"):
        monkeypatch.setattr(trees, name, tmp_path / name.lower())
    monkeypatch.setattr(scan, "SCANS", tmp_path / "scan")
    (tmp_path / "plan").mkdir()
    (tmp_path / "plan/scan.json").write_text(json.dumps({"449_122": ["CLSS_2024", "a", 100], "450_122": ["LSS_2011-2015", "b", 100]}))
    rows, cols = np.mgrid[:200, :2000] + 0.5
    tall = np.maximum(shape((rows - 100)**2 + (cols - 1000.3)**2, 18, 5, 6), shape((rows - 50)**2 + (cols - 1500.5)**2, 12, 4, 4))

    def read(square, source, box):
        west = 0 if square == "449_122" else 1000
        z, green = tall[:, west:west + 1000], tall[:, west:west + 1000] > 0
        r, c = np.mgrid[:200, :1000]
        cell = (r * 1000 + c).astype(np.int32)
        return [(cell.ravel(), np.full(cell.size, 300, np.float32), np.full(cell.size, 2, np.uint8)), (cell[green], (300 + z[green]).astype(np.float32), np.full(green.sum(), 5, np.uint8))], 7
    monkeypatch.setattr(trees, "read", read)
    return tmp_path


def test_a_tree_on_the_edge_of_two_chunks_is_there_once(country):
    work = trees.chunks()
    assert list(work) == ["E445N120-trees", "E450N120-trees"]
    for name, about in work.items():
        trees.build(name, about, lambda _: None)
    west, east = (json.loads((country / "results" / n / "chunk.json").read_text()) for n in work)
    assert (west["trees"], east["trees"]) == (0, 2) and east["old_scan"] == ["450_122"] and east["fetched_MB"] == 0
    assert not (country / "work/E450N120-trees").exists()
    files = sorted((country / "results/E450N120-trees").glob("*.bin"))
    rows = np.concatenate([decode(f.read_bytes()) for f in files])
    assert sorted((rows[:, 3] / 2).round().tolist()) == [12, 18] and [f.name for f in files] == sorted(east["files"])
    # The western chunk has no tree, and says so with files that are empty.
    assert west["files"] and all(len(decode((country / "results/E445N120-trees" / f).read_bytes())) == 0 for f in west["files"])


def test_cells_without_points_are_like_those_near_them_but_not_far_from_any():
    points = [(np.array([500_500, 500_502, 500_502, 500_502], np.int32), np.array([300, 300, 312, 305], np.float32), np.array([2, 2, 5, 4], np.uint8))]
    ground, top, roof, layers = trees.grids(points)
    assert ground[0, 0] == 300 and top[500, 502] == 12 and top[500, 500] == 0 and np.isnan(top[500, 501])
    assert np.flatnonzero(layers[:, 500, 502]).tolist() == [2, 6]
    _, tall, _ = trees.around("450_122", {"450_122": (ground, top, roof, layers)})
    at = 500 + MARGIN
    assert tall[at, at + 3] == 12 and tall[at, at + 6] == 0
    assert trees.grids([(np.array([5], np.int32), np.array([3], np.float32), np.array([5], np.uint8))]) is None
