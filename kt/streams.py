"""Streams a walker has to cross on foot: mapped waterways without the parts under roads and bridges."""
import json

import shapely


def streams_json(waterways, highways, crs, bridge_gap_m=40):
    """Compact JSON text: [[name, [lon, lat, lon, lat, ...]], ...]"""
    if not len(waterways):
        return "[]"
    keep = highways[[(c == "road") or (isinstance(b, str) and b != "no")
                     for c, b in zip(highways.get("class", []), highways.get("bridge", [None] * len(highways)))]] \
        if len(highways) else highways
    ww = waterways.copy()
    ww["geometry"] = ww.geometry.simplify(5)
    if len(keep):
        ww["geometry"] = ww.geometry.difference(shapely.union_all(keep.geometry.buffer(bridge_gap_m).values))
    ww = ww[~ww.geometry.is_empty].set_crs(crs, allow_override=True).to_crs(4326).explode(index_parts=False)
    names = ww["name"] if "name" in ww else [None] * len(ww)
    rows = [[n if isinstance(n, str) else "", [round(v, 5) for p in g.coords for v in p[:2]]]
            for n, g in zip(names, ww.geometry) if g.geom_type == "LineString"]
    return json.dumps(rows, separators=(",", ":"), ensure_ascii=False)
