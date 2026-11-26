import numpy as np

from kt import costmodel as cm


def test_slope_curve_interp_and_cutoff(cost_cfg):
    s = np.array([0, 5, 10, 15, 35, 35.01, np.nan])
    m = cm.slope_multiplier(s, cost_cfg["slope_curve"], 35)
    np.testing.assert_allclose(m[:5], [1.0, 1.2, 1.4, 2.2, 16.0])
    assert np.isinf(m[5]) and np.isinf(m[6])


def test_cost_rises_monotonically(cost_cfg):
    s = np.linspace(0, 35, 100)
    m = cm.slope_multiplier(s, cost_cfg["slope_curve"], 35)
    assert np.all(np.diff(m) >= 0)


def test_trail_cheaper_and_overrides_steep(cost_cfg):
    slope = np.array([[0.0, 0.0, 40.0, 40.0]])
    trail = np.array([[np.nan, 0.5, np.nan, 0.5]])
    m = cm.combine(slope, cost_cfg, trail_factor=trail)
    assert m[0, 0] == 1.0 and m[0, 1] == 0.5
    assert np.isinf(m[0, 2])
    assert m[0, 3] == 16.0 * 0.5


def test_trail_override_can_be_disabled(cost_cfg):
    cost_cfg = {**cost_cfg, "trails_override_max_slope": False, "trails_override_blocks": False}
    slope = np.array([[40.0, 0.0]])
    trail = np.array([[0.5, 0.5]])
    block = np.array([[False, True]])
    m = cm.combine(slope, cost_cfg, trail_factor=trail, soft_block=block)
    assert np.isinf(m).all()


def test_soft_vs_hard_blocks(cost_cfg):
    slope = np.zeros((1, 4))
    trail = np.array([[0.6, np.nan, 0.6, np.nan]])
    soft = np.array([[True, True, False, False]])
    hard = np.array([[False, False, True, False]])
    m = cm.combine(slope, cost_cfg, trail_factor=trail, soft_block=soft, hard_block=hard)
    assert m[0, 0] == 0.6          # bridge: trail beats water/building
    assert np.isinf(m[0, 1])       # water off trail
    assert np.isinf(m[0, 2])       # sea / manual block always wins
    assert m[0, 3] == 1.0


def test_multipliers_and_add(cost_cfg):
    slope = np.zeros((1, 3))
    trail = np.array([[np.nan, 0.5, np.nan]])
    soft = np.array([[3.0, 3.0, 1.0]])   # stream
    hard = np.array([[1.0, 20.0, 1.0]])  # fence
    add = np.array([[0.0, 0.0, 2.5]])
    m = cm.combine(slope, cost_cfg, trail_factor=trail, soft_multiplier=soft, hard_multiplier=hard, add=add)
    np.testing.assert_allclose(m, [[3.0, 10.0, 3.5]])


def test_encode_decode():
    m = np.array([1.0, 0.004, 16.0, 1e9, np.inf])
    v = cm.encode(m)
    assert v.dtype == np.uint16
    assert v.tolist() == [100, 1, 1600, 65534, 65535]
    d = cm.decode(v)
    assert d[0] == 1.0 and d[2] == 16.0 and np.isinf(d[4])
