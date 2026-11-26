"""Grid definition and the compact binary grid format read by the app.

Format (see SPEC.md):
  8 bytes  magic b"KTGRID1\\0"
  4 bytes  uint32 LE header length N
  N bytes  JSON header, space-padded so the data starts on an 8-byte boundary
  data     width*height cells, row-major, north row first, little-endian
"""
from __future__ import annotations

import json
import math
import pathlib
import struct
from dataclasses import dataclass

import numpy as np
from affine import Affine
from pyproj import CRS, Transformer

MAGIC = b"KTGRID1\0"
DTYPES = {"uint16": "<u2", "int16": "<i2", "uint8": "u1", "float32": "<f4"}


@dataclass(frozen=True)
class GridSpec:
    crs: str
    cell: float
    origin_x: float  # west edge
    origin_y: float  # north edge
    width: int
    height: int

    @property
    def transform(self) -> Affine:
        return Affine(self.cell, 0, self.origin_x, 0, -self.cell, self.origin_y)

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return (
            self.origin_x,
            self.origin_y - self.height * self.cell,
            self.origin_x + self.width * self.cell,
            self.origin_y,
        )

    def cell_center(self, row: int, col: int) -> tuple[float, float]:
        return (self.origin_x + (col + 0.5) * self.cell, self.origin_y - (row + 0.5) * self.cell)

    def header(self) -> dict:
        return {
            "crs": self.crs,
            "proj4": _proj4(self.crs),
            "cell_size": self.cell,
            "origin_x": self.origin_x,
            "origin_y": self.origin_y,
            "width": self.width,
            "height": self.height,
            "row_order": "north_to_south",
        }


def _proj4(crs: str) -> str:
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return CRS.from_user_input(crs).to_proj4()


def grid_from_bbox(bbox_wgs84, crs: str, cell: float) -> GridSpec:
    """Smallest cell-aligned grid in `crs` that covers the WGS84 bbox."""
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    minx, miny, maxx, maxy = t.transform_bounds(*bbox_wgs84, densify_pts=21)
    minx = math.floor(minx / cell) * cell
    miny = math.floor(miny / cell) * cell
    maxx = math.ceil(maxx / cell) * cell
    maxy = math.ceil(maxy / cell) * cell
    return GridSpec(crs, float(cell), float(minx), float(maxy),
                    int(round((maxx - minx) / cell)), int(round((maxy - miny) / cell)))


def write_grid(path: str | pathlib.Path, array: np.ndarray, header: dict) -> None:
    dtype = header["dtype"]
    if dtype not in DTYPES:
        raise ValueError(f"unsupported dtype {dtype}")
    h, w = array.shape
    if (h, w) != (header["height"], header["width"]):
        raise ValueError(f"array shape {array.shape} != header {header['height']}x{header['width']}")
    hdr = json.dumps(header, separators=(",", ":")).encode()
    pad = (-(len(MAGIC) + 4 + len(hdr))) % 8
    hdr += b" " * pad
    with open(path, "wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<I", len(hdr)))
        f.write(hdr)
        f.write(np.ascontiguousarray(array.astype(DTYPES[dtype])).tobytes())


def read_grid(path: str | pathlib.Path) -> tuple[dict, np.ndarray]:
    buf = pathlib.Path(path).read_bytes()
    if buf[:8] != MAGIC:
        raise ValueError(f"{path}: not a KTGRID1 file")
    (n,) = struct.unpack("<I", buf[8:12])
    header = json.loads(buf[12:12 + n].decode())
    off = 12 + n
    arr = np.frombuffer(buf, dtype=DTYPES[header["dtype"]], offset=off,
                        count=header["width"] * header["height"])
    return header, arr.reshape(header["height"], header["width"])
