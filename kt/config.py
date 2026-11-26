"""Config loading shared by every pipeline script."""
from __future__ import annotations

import argparse
import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_config(path: str | pathlib.Path | None = None) -> dict[str, Any]:
    p = pathlib.Path(path) if path else ROOT / "config.yaml"
    cfg = yaml.safe_load(p.read_text())
    base = p.resolve().parent
    b = cfg["area"]["bbox"]
    if not (b["min_lon"] < b["max_lon"] and b["min_lat"] < b["max_lat"]):
        raise ValueError(f"bad bbox in {p}: {b}")
    curve = cfg["cost"]["slope_curve"]
    xs = [pt[0] for pt in curve]
    if xs != sorted(xs) or len(set(xs)) != len(xs):
        raise ValueError("cost.slope_curve must be sorted by slope with unique slopes")
    if cfg.get("crs", "auto") == "auto":  # UTM zone from the bbox centre, so any region gets metres
        lon, lat = (b["min_lon"] + b["max_lon"]) / 2, (b["min_lat"] + b["max_lat"]) / 2
        cfg["crs"] = f"EPSG:{(32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1}"
    cfg["_paths"] = {k: (base / v).resolve() for k, v in cfg["paths"].items()}
    for k in ("work", "out"):
        cfg["_paths"][k].mkdir(parents=True, exist_ok=True)
    return cfg


def bbox_tuple(cfg) -> tuple[float, float, float, float]:
    """(min_lon, min_lat, max_lon, max_lat)"""
    b = cfg["area"]["bbox"]
    return (b["min_lon"], b["min_lat"], b["max_lon"], b["max_lat"])


def work(cfg, *parts) -> pathlib.Path:
    p = cfg["_paths"]["work"].joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def out(cfg, *parts) -> pathlib.Path:
    p = cfg["_paths"]["out"].joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def cli(description: str) -> dict[str, Any]:
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--config", default=None, help="path to config.yaml")
    args = ap.parse_args()
    return load_config(args.config)
