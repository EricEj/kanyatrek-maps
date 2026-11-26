import numpy as np

from kt.places import MINZOOM, RANK, summit_minzoom, summit_name
from kt.summits import prominent_summits


def two_hills(n=60):
    """Two cones on a plain at 100 m: A = 500 m, B = 400 m, joined by a saddle at 300 m."""
    y, x = np.mgrid[0:n, 0:n].astype(float)
    a = 500 - 20 * np.hypot(y - 30, x - 18)
    b = 400 - 20 * np.hypot(y - 30, x - 42)
    dem = np.maximum(np.maximum(a, b), 100.0)
    dem[25:36, 18:43] = np.maximum(dem[25:36, 18:43], 300.0)   # ridge between them
    return dem


def test_prominence_of_two_hills():
    s = prominent_summits(two_hills(), min_prominence=50)
    assert [(r, c, e) for r, c, e, _ in s] == [(30, 18, 500.0), (30, 42, 400.0)]
    assert s[0][3] == 400.0          # highest: down to the lowest cell (100 m)
    assert s[1][3] == 100.0          # B: 400 down to the 300 m saddle


def test_small_bumps_and_low_ground_are_ignored():
    dem = two_hills()
    dem[10, 10] = 130.0              # 30 m bump on the plain
    s = prominent_summits(dem, min_prominence=50)
    assert len(s) == 2
    assert len(prominent_summits(dem, min_prominence=50, min_elevation=450)) == 1
    assert len(prominent_summits(dem, min_prominence=150)) == 1


def test_edges_and_nodata_are_skipped():
    dem = two_hills()
    dem[0, 5] = 900.0                # on the grid edge: hill may continue outside
    dem[29, 42] = np.nan             # next to B
    s = prominent_summits(dem, min_prominence=50)
    assert [(r, c) for r, c, _, _ in s] == [(30, 18)]


def test_pooled_matches_full_resolution():
    full = prominent_summits(two_hills(), min_prominence=50)
    pooled = prominent_summits(two_hills(), min_prominence=50, pool=2)
    assert [(r, c, e) for r, c, e, _ in pooled] == [(r, c, e) for r, c, e, _ in full]


def test_summit_category():
    assert RANK["peak"] < RANK["summit"] < RANK["waterfall"]
    assert len(set(RANK.values())) == len(RANK)
    assert MINZOOM["summit"] == 12
    assert summit_minzoom(300) == 11 and summit_minzoom(150) == 12 and summit_minzoom(70) == 13
    assert summit_name(1240.4) == "Hilltop 1,240 m"
