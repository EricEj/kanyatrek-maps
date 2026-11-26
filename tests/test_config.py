import pytest
import yaml

from kt.config import bbox_tuple, load_config, ROOT


def test_default_config_loads():
    cfg = load_config()
    assert bbox_tuple(cfg) == (77.1, 8.0, 77.6, 8.6)
    assert cfg["cost"]["max_slope_deg"] == 35
    assert cfg["cell_size_m"] == 30


def test_bad_curve_rejected(tmp_path):
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    cfg["cost"]["slope_curve"] = [[0, 1], [20, 3], [10, 2]]
    cfg["paths"] = {"work": str(tmp_path / "w"), "out": str(tmp_path / "o"), "layers": "layers"}
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError):
        load_config(p)
