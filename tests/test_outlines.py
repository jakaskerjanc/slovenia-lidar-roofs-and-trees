import numpy as np
import shapely

from roofs.outlines import apart, clean


def test_a_spike_thinner_than_a_centimetre_is_removed():
    # From Piran: Roofer gave up on 1,148 buildings because of this one.
    spike = shapely.Polygon([(388513.5724850066, 43945.83340266254), (388514.12340266234, 43954.33751499932), (388522.7114846572, 43953.77699092469),
                             (388522.7033998487, 43953.777512530796), (388522.15293981443, 43945.28045159702)])
    assert spike.is_valid
    out, = apart([spike])
    assert out.is_valid and abs(out.area - spike.area) < 0.2
    c = shapely.points(shapely.get_coordinates(out)[:-1])
    assert min(a.distance(b) for i, a in enumerate(c) for b in c[:i]) >= 0.01
    # Whole centimetres, so what is valid stays valid when rounded again.
    assert shapely.Polygon(shapely.get_coordinates(out).round(2)).is_valid


def test_the_smaller_outline_keeps_the_shared_part():
    big, small = apart([shapely.box(0, 0, 10, 10), shapely.box(8, 0, 12, 5)])
    assert small.area == 20 and big.area == 90


def test_outlines_of_one_building_are_numbered_from_the_largest():
    shapes = np.array([shapely.box(450000, 122000, 450005, 122005), shapely.box(450020, 122000, 450040, 122010),
                       shapely.union_all([shapely.box(451000, 122000, 451010, 122010), shapely.box(451020, 122000, 451025, 122005)]), shapely.box(0, 0, 1, 1)], object)
    rows = clean(["a", "a", "b", "c"], ["1", "1", None, None], np.array([5.0, 6.0, np.nan, 1.0]), shapes)
    assert rows["id"] == ["a", "a~1", "b", "b~1"]  # and c is too small
    assert [round(p.area) for p in rows["poly"]] == [200, 25, 100, 25]
    assert rows["height"] == [6.0, 5.0, None, None] and rows["square"] == ["450_122", "450_122", "451_122", "451_122"]
