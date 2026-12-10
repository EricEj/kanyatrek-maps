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


def squares(row):  # trail rows: [name, km, x0, y0, x1, y1, line]; every square the trail's box touches
    x0, y0, x1, y1 = row[2:6]
    return {(x, y) for x in range(math.floor(min(x0, x1)), math.floor(max(x0, x1)) + 1)
            for y in range(math.floor(min(y0, y1)), math.floor(max(y0, y1)) + 1)}


def built():
    out = subprocess.run(["gh", "run", "list", "-R", REPO, "--workflow", "build-region.yml", "-L", "5000",
                          "--json", "conclusion,displayTitle"], capture_output=True, text=True, check=True).stdout
    return {r["displayTitle"].split()[-1] for r in json.loads(out) if r["conclusion"] == "success"}


if __name__ == "__main__":
    assert rid(-68, -55) == "6800w5500s-6700w5400s" and squares(["", 0, 0.5, 0.5, 1.2, 0.7, ""]) == {(0, 0), (1, 0)}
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
