import numpy as np
import shapely

from roofs.outlines import apart
from roofs.places import chunk_corner, chunk_name, corner, square_at
from roofs import scan
from roofs.scan import Cube, in_boxes, runs, touching


def test_square_names_go_both_ways():
    assert square_at(450303, 122330) == "450_122"
    assert corner("450_122") == (450000, 122000)


def test_only_cubes_that_touch_a_box_are_chosen():
    big, near, far = Cube(0, 0, 1000, 0, 10, 5), Cube(0, 0, 250, 10, 10, 5), Cube(750, 750, 250, 20, 10, 5)
    assert touching([big, near, far], np.array([[10.0, 10, 20, 20]])) == [big, near]


def test_cubes_far_apart_in_the_file_are_fetched_apart():
    a, b, c = Cube(0, 0, 1, 0, 100, 1), Cube(0, 0, 1, 100, 100, 1), Cube(0, 0, 1, 9_000_000, 100, 1)
    assert runs([c, b, a]) == [[a, b], [c]]


def test_points_outside_all_boxes_are_dropped():
    boxes = np.array([[450010.0, 122010, 450020, 122020]])
    x, y = np.array([450015.0, 450030.0]), np.array([122015.0, 122015.0])
    assert in_boxes(x, y, boxes, (450000, 122000)).tolist() == [True, False]


def test_a_box_that_reaches_over_the_edge_keeps_its_part():
    boxes = np.array([[449990.0, 122010, 450005, 122020]])
    assert in_boxes(np.array([450002.0, 450500.0]), np.array([122015.0, 122015.0]), boxes, (450000, 122000)).tolist() == [True, False]


def test_the_smaller_outline_keeps_what_two_share():
    large, small = shapely.box(0, 0, 10, 10), shapely.box(8, 0, 12, 4)
    a, b = apart([large, small])
    assert b.area == 16 and a.area == 92
    assert apart([large, large])[0] is None or apart([large, large])[1] is None


def test_a_chunk_is_named_by_its_corner():
    assert chunk_name(450, 122) == chunk_name(454, 124) == "E450N120"
    assert chunk_corner("E375N45") == (375000, 45000)


def test_a_file_put_there_by_hand_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, "SCANS", tmp_path)
    x = np.arange(450000.5, 450100, 1)
    cloud = np.stack([x, np.full(100, 122050.0), np.full(100, 300.0)], 1)
    scan.write(tmp_path / "GKOT_450_122.laz", cloud, np.full(100, scan.BUILDING, np.uint8))
    assert scan.by_hand("50_122") is None and scan.by_hand("450_12") is None
    xyz, cls, sample, numbers = scan.fetch("450_122", None, np.array([[450010.0, 122040, 450020, 122060]]), (450000, 122000))
    assert 10 <= len(xyz) <= 12 and (cls == scan.BUILDING).all() and numbers["survey"] == "file GKOT_450_122.laz"
    assert len(sample) == 20  # one in five metres, of the whole square
    assert scan.fetch("451_122", None, np.zeros((1, 4)), (451000, 122000)) is None
