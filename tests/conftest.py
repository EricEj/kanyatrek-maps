import importlib.util
import pathlib

import pytest

from kt.grid import GridSpec

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_script(name):
    """Import a numbered script (e.g. 05_cost_grid.py) as a module."""
    spec = importlib.util.spec_from_file_location(name.replace(".py", "").lstrip("0123456789_"), ROOT / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def grid():
    # 10 x 8 cells of 30 m in UTM 43N
    return GridSpec("EPSG:32643", 30.0, 700_000.0, 950_000.0, 10, 8)


@pytest.fixture
def cost_cfg():
    return {
        "max_slope_deg": 35,
        "slope_curve": [[0, 1.0], [10, 1.4], [20, 3.0], [35, 16.0]],
        "off_trail_factor": 1.0,
        "trails_override_max_slope": True,
        "trails_override_blocks": True,
    }
