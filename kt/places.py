"""Classify OSM features into landmark categories for labels and search (pure, testable)."""
from __future__ import annotations

import re

# (category, matcher on tags, min zoom to show on the map). First match wins.
RULES: list[tuple[str, dict[str, set[str] | None], int]] = [
    ("city", {"place": {"city"}}, 8),
    ("town", {"place": {"town"}}, 9),
    ("village", {"place": {"village", "suburb"}}, 11),
    ("hamlet", {"place": {"hamlet", "locality", "neighbourhood", "island", "islet"}}, 13),
    ("peak", {"natural": {"peak", "hill", "volcano"}}, 11),
    ("waterfall", {"waterway": {"waterfall"}, "natural": {"waterfall"}}, 11),
    ("dam", {"waterway": {"dam", "weir"}}, 12),
    ("lighthouse", {"man_made": {"lighthouse"}}, 11),
    ("viewpoint", {"tourism": {"viewpoint"}}, 12),
    ("attraction", {"tourism": {"attraction", "museum", "gallery", "theme_park", "zoo"}}, 12),
    ("historic", {"historic": None}, 13),
    ("camp", {"tourism": {"camp_site", "picnic_site", "alpine_hut", "wilderness_hut"}}, 13),
    ("beach", {"natural": {"beach"}}, 12),
    ("cave", {"natural": {"cave_entrance"}}, 13),
    ("spring", {"natural": {"spring"}, "amenity": {"drinking_water"}}, 14),
    ("worship", {"amenity": {"place_of_worship"}}, 14),
    ("hospital", {"amenity": {"hospital", "clinic"}, "healthcare": {"hospital", "clinic"}}, 13),
    ("police", {"amenity": {"police"}}, 14),
    ("school", {"amenity": {"school", "college", "university"}}, 14),
    ("rail", {"railway": {"station", "halt"}}, 12),
    ("bus", {"amenity": {"bus_station"}, "highway": {"bus_stop"}}, 14),
    ("fuel", {"amenity": {"fuel"}}, 14),
]

# Search ranking: smaller = shown first.
RANK = {c: i for i, (c, _, _) in enumerate(RULES)}
MINZOOM = {c: z for c, _, z in RULES}
# Hilltops found in the DEM (not from OSM tags): ranked right after OSM peaks.
RANK = {**{c: r + (r > RANK["peak"]) for c, r in RANK.items()}, "summit": RANK["peak"] + 1}
MINZOOM["summit"] = 12


def summit_minzoom(prominence: float) -> int:
    """Big, separate hills show earlier than small ones."""
    return 11 if prominence >= 250 else 12 if prominence >= 120 else 13


def summit_name(ele: float) -> str:
    return f"Hilltop {round(ele):,} m"

LATIN = re.compile(r"^[\x00-ɏḀ-ỿ -⁯\s]+$")


def classify(tags: dict) -> str | None:
    for cat, match, _ in RULES:
        for key, values in match.items():
            v = tags.get(key)
            if v is None or v != v:  # None or NaN
                continue
            if values is None or v in values:
                return cat
    return None


def is_latin(s: str | None) -> bool:
    return bool(s) and bool(LATIN.match(s))


def label_for(tags: dict) -> str | None:
    """Map label: English name, else the name if it is Latin script.

    MapLibre Native cannot shape Tamil/Malayalam text, so non-Latin names are kept for
    search (shown in native UI text) but not drawn on the map.
    """
    for key in ("name:en", "name", "official_name", "alt_name"):
        v = tags.get(key)
        if isinstance(v, str) and is_latin(v):
            return v.strip()
    return None


def search_names(tags: dict) -> list[str]:
    out = []
    for key in ("name:en", "name", "name:ta", "name:ml", "alt_name", "official_name", "old_name"):
        v = tags.get(key)
        if isinstance(v, str):
            for part in v.split(";"):
                part = part.strip()
                if part and part not in out:
                    out.append(part)
    return out


def parse_ele(v) -> float | None:
    if not isinstance(v, str):
        return None
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*(m|ft)?", v)
    if not m:
        return None
    x = float(m.group(1))
    return round(x * 0.3048) if m.group(2) == "ft" else round(x)


SETTLEMENTS = ("city", "town", "village")


def nearest_settlement(points, settlements):
    """For each (lon, lat) point, the name of the nearest settlement (name, lon, lat).

    Uses an equirectangular projection around the data's mean latitude, which is accurate
    to well under 1% over a district-sized area. Returns None when there are no settlements.
    """
    import math

    import numpy as np
    from scipy.spatial import cKDTree

    if not settlements:
        return [None] * len(points)
    lat0 = math.radians(sum(s[2] for s in settlements) / len(settlements))
    k = math.cos(lat0)
    tree = cKDTree(np.array([[s[1] * k, s[2]] for s in settlements]))
    _, idx = tree.query(np.array([[p[0] * k, p[1]] for p in points]))
    return [settlements[i][0] for i in np.atleast_1d(idx)]
