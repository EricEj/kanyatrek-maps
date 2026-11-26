"""Offline label fonts (glyph PBFs) for MapLibre, SIL Open Font License.

Downloads the Latin glyph ranges of Noto Sans from the protomaps/basemaps-assets repository.
Output: out/fonts/<Font Name>/<start>-<end>.pbf
"""
import requests

from kt.config import cli, out

BASE = "https://raw.githubusercontent.com/protomaps/basemaps-assets/main/fonts/{font}/{rng}.pbf"
FONTS = ["Noto Sans Regular", "Noto Sans Medium", "Noto Sans Italic"]
# Basic Latin .. Latin Extended, Latin Extended Additional, punctuation/symbols
RANGES = [(0, 255), (256, 511), (512, 767), (768, 1023), (7680, 7935), (8192, 8447), (8448, 8703)]


def main():
    cfg = cli(__doc__)
    total = 0
    for font in FONTS:
        for a, b in RANGES:
            dest = out(cfg, "fonts", font, f"{a}-{b}.pbf")
            if dest.exists() and dest.stat().st_size > 0:
                total += dest.stat().st_size
                continue
            url = BASE.format(font=font.replace(" ", "%20"), rng=f"{a}-{b}")
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            dest.write_bytes(r.content)
            total += len(r.content)
        print(f"  {font}: {len(RANGES)} ranges")
    print(f"wrote out/fonts ({total / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
