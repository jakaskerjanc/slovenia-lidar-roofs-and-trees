import shapely

from roofs.outlines import apart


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
