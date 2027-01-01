import numpy as np
import pytest
import shapely
from shapely.geometry import LineString, box

from rowwidth import transects as tr


def measure(roadbed=(), sidewalk=(), median=(), line=((0, 0), (0, 200)), reverse=False, **kw):
    """Measure one transect at the middle of a street (by default running north)."""
    lines = np.array([LineString(line)])
    m = tr.measure(lines, np.array([reverse]), np.array([0]), np.array([lines[0].length / 2]),
                   tr.Layer(list(roadbed)), tr.Layer(list(sidewalk)), tr.Layer(list(median)), **kw)
    return {k: v[0] for k, v in m.items()}


ROAD = box(-15, 0, 15, 200)
LEFT, RIGHT = box(-25, 0, -15, 200), box(15, 0, 27, 200)  # 10 ft and 12 ft


def test_simple_street():
    m = measure([ROAD], [LEFT, RIGHT])
    assert (m["roadbed_ft"], m["left_sw_ft"], m["right_sw_ft"]) == pytest.approx((30, 10, 12))
    assert m["total_row_ft"] == pytest.approx(52)
    assert m["geometry"].length == pytest.approx(52)
    assert m["quality"] == tr.MEASURED


def test_left_and_right_follow_traffic():
    m = measure([ROAD], [LEFT, RIGHT], reverse=True)
    assert (m["left_sw_ft"], m["right_sw_ft"]) == pytest.approx((12, 10))


def test_diagonal_street_has_the_same_width():
    def turn(g):
        return shapely.transform(g, lambda c: c @ np.array([[.8, .6], [-.6, .8]]))
    line = shapely.get_coordinates(turn(LineString([(0, 0), (0, 200)])))
    m = measure([turn(ROAD)], [turn(LEFT), turn(RIGHT)], line=line)
    assert m["total_row_ft"] == pytest.approx(52)


def test_median_on_top_of_roadbed_is_counted_once():
    m = measure([ROAD], [LEFT, RIGHT], [box(-3, 0, 3, 200)])
    assert (m["roadbed_ft"], m["median_ft"]) == pytest.approx((24, 6))
    assert m["total_row_ft"] == pytest.approx(52)


def test_sidewalk_on_top_of_a_median_is_counted_once():
    m = measure([ROAD], [LEFT, RIGHT, box(-2, 0, 2, 200)], [box(-3, 0, 3, 200)])
    assert (m["roadbed_ft"], m["median_ft"]) == pytest.approx((24, 2))
    assert m["total_row_ft"] == pytest.approx(52)


def test_median_between_two_roadbeds():
    m = measure([box(-15, 0, -3, 200), box(3, 0, 15, 200)], [LEFT, RIGHT], [box(-3, 0, 3, 200)])
    assert (m["roadbed_ft"], m["median_ft"]) == pytest.approx((24, 6))


def test_overlapping_polygons_are_not_double_counted():
    m = measure([ROAD, box(-15, 50, 5, 150)], [LEFT, RIGHT, LEFT])
    assert m["total_row_ft"] == pytest.approx(52)


def test_missing_sidewalk_is_assumed_and_flagged():
    m = measure([ROAD], [LEFT])
    assert m["right_sw_ft"] == tr.DEFAULT_SIDEWALK_FT
    assert m["right_sw_assumed"] and not m["left_sw_assumed"]
    assert m["quality"] == tr.ASSUMED_SIDEWALK


def test_intersection_is_flagged():
    cross_street = box(-200, 80, 200, 120)
    m = measure([ROAD, cross_street], [box(-25, 0, -15, 80), box(15, 0, 27, 80)])
    assert m["quality"] == tr.NO_EDGE


def test_nothing_beyond_the_outer_sidewalk_counts():
    m = measure([ROAD, box(30, 0, 55, 200)], [LEFT, RIGHT])
    assert m["roadbed_ft"] == pytest.approx(30)


def test_wide_street_needs_a_longer_transect():
    road, walks = [box(-80, 0, 80, 200)], [box(-90, 0, -80, 200), box(80, 0, 90, 200)]
    assert measure(road, walks)["quality"] == tr.NO_EDGE
    assert measure(road, walks, half_len=120)["total_row_ft"] == pytest.approx(180)


def test_no_polygons_at_all():
    m = measure()
    assert (m["roadbed_ft"], m["total_row_ft"]) == (0, 30)


@pytest.mark.parametrize("length,expected", [
    (19, []), (25, []), (30, [15]), (49.9, [15]), (50, [15, 35]), (100, [15, 35, 55, 75])])
def test_sample_points(length, expected):
    lines = np.array([LineString([(0, 0), (length, 0)])])
    _, dist = tr.sample_points(lines)
    assert dist.tolist() == expected


def test_sample_points_restart_on_each_line():
    lines = np.array([LineString([(0, 0), (x, 0)]) for x in (50, 10, 30)])
    idx, dist = tr.sample_points(lines)
    assert (idx.tolist(), dist.tolist()) == ([0, 0, 2], [15, 35, 15])


def test_covered_matches_brute_force():
    rng = np.random.default_rng(0)
    arm, start = rng.integers(0, 20, 200), rng.integers(0, 50, 200).astype(float)
    end = start + rng.integers(1, 15, 200)
    got = tr.Intervals(arm, start, end).covered(21)
    for a in range(21):
        feet = {x for s, e in zip(start[arm == a], end[arm == a]) for x in range(int(s), int(e))}
        assert got[a] == pytest.approx(len(feet))


def test_subdivide_keeps_the_shape():
    blob = shapely.Point(0, 0).buffer(100, quad_segs=200).difference(shapely.Point(20, 0).buffer(30))
    parts = tr.subdivide(np.array([blob], dtype=object), max_vertices=40)
    assert shapely.get_num_coordinates(parts).max() <= 40
    assert shapely.area(parts).sum() == pytest.approx(blob.area)
    assert shapely.union_all(parts).symmetric_difference(blob).area == pytest.approx(0, abs=1e-6)
