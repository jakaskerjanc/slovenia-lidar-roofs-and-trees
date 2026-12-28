import numpy as np
import shapely

from roofs.outlines import apart
from roofs.places import corner, square_at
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
