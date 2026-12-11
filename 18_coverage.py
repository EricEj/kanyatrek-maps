"""Every trail the app lists must have its ready-made map. Run after changing any trail list or after builds.

Usage: python3 18_coverage.py           lists trails whose 1° squares aren't built (exit 1 if any)
       python3 18_coverage.py --build   also starts the builds for those squares (20 at a time)
"""
import glob, json, math, subprocess, sys, time
from pathlib import Path

REPO = "EricEj/kanyatrek-maps"
FIND = Path(__file__).parent.parent / "app/assets/find"


def rid(x, y):  # 1° square id, same as regionId in worker/index.js
    p = lambda v, a, b: f"{round(abs(v) * 100)}{a if v >= 0 else b}"
    return f"{p(x, 'e', 'w')}{p(y, 'n', 's')}-{p(x + 1, 'e', 'w')}{p(y + 1, 'n', 's')}"


B64U = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def line(code):  # same as decodeRoute in app/src/story/fun.ts
    buf = bits = 0; data = []
    for ch in code:
        v = B64U.find(ch)
        if v < 0: continue
        buf = (buf << 6) | v; bits += 6
        if bits >= 8: bits -= 8; data.append((buf >> bits) & 255)
    vals, i = [], 0
    while i < len(data):
        z = 0; mul = 1
        while True:
            b = data[i]; i += 1; z += (b & 127) * mul; mul *= 128
            if not (b & 128 and i < len(data)): break
        vals.append(-(z + 1) // 2 if z % 2 else z // 2)
    x = y = 0; out = []
    for j in range(0, len(vals) - 1, 2):
        x += vals[j]; y += vals[j + 1]; out.append((x / 1e5, y / 1e5))
    return out


def snap(v, up):  # same as snap in worker/index.js
    return round((math.ceil(v / 0.05 - 1e-9) if up else math.floor(v / 0.05 + 1e-9)) * 0.05 * 100) / 100


def squares(row):
    """The 1° squares the app asks for: the whole line plus 0.03° (offerTrailMap in App.tsx), snapped like the worker."""
    pts = line(row[6]) or [tuple(row[2:4]), tuple(row[4:6])]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    w, s, e, n = snap(min(xs) - 0.03, False), snap(min(ys) - 0.03, False), snap(max(xs) + 0.03, True), snap(max(ys) + 0.03, True)
    if (e - w) * (n - s) > 1.5:  # the app says "too long for one map" and asks for nothing
        return set()
    return {(x, y) for x in range(math.floor(w), math.ceil(e)) for y in range(math.floor(s), math.ceil(n))}


def built():
    out = subprocess.run(["gh", "run", "list", "-R", REPO, "--workflow", "build-region.yml", "-L", "5000",
                          "--json", "conclusion,displayTitle"], capture_output=True, text=True, check=True).stdout
    return {r["displayTitle"].split()[-1] for r in json.loads(out) if r["conclusion"] == "success"}


if __name__ == "__main__":
    assert rid(-68, -55) == "6800w5500s-6700w5400s" and squares(["", 0, 0.5, 0.5, 1.2, 0.7, ""]) == {(0, 0), (1, 0)} and line("AAACAA") == [(0.0, 0.0), (1e-05, 0.0)]
    ready, need = built(), {}
    for f in sorted(glob.glob(str(FIND / "*trails.json"))):
        for row in json.load(open(f)):
            for c in squares(row):
                if rid(*c) not in ready:
                    need.setdefault(c, []).append(row[0])
    for c, names in sorted(need.items()):
        print(rid(*c), len(names), "trails, e.g.", names[0])
    print(len(need), "squares missing")
    if need and "--build" in sys.argv:
        for x, y in sorted(need):
            while int(subprocess.run(["gh", "run", "list", "-R", REPO, "-L", "100", "--json", "status", "-q",
                                      '[.[]|select(.status!="completed")]|length'], capture_output=True, text=True).stdout or 20) >= 20:
                time.sleep(60)
            subprocess.run(["gh", "workflow", "run", "build-region.yml", "-R", REPO, "-f", f"id={rid(x, y)}", "-f", f"bbox={x},{y},{x + 1},{y + 1}"])
            time.sleep(15)
    sys.exit(1 if need else 0)
