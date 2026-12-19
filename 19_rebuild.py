"""Build every finished region again (e.g. after a pipeline fix). Each old map stays served until its new one is in;
a failed rebuild leaves the old map (the server counts any region with a manifest as ready).

Usage: nohup .venv/bin/python 19_rebuild.py > work/rebuild.log 2>&1 &   (safe to run again: skips ones already started)
Order: the ids given on the command line first, then the rest. Failed ones are tried once more at the end.
"""
import importlib.util, json, re, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location("premake", Path(__file__).parent / "15_premake.py")
pm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pm)
DONE = Path(__file__).parent / "work/rebuild-done.txt"


def runs(status):
    out = subprocess.run(["gh", "run", "list", "-R", pm.REPO, "-L", "5000", "--status", status, "--json", "displayTitle,createdAt"],
                         capture_output=True, text=True, timeout=600).stdout
    return [(r["displayTitle"].split()[-1], r["createdAt"]) for r in json.loads(out or "[]")]


def bbox(i):  # inverse of pm.rid
    return [(-1 if v[-1] in "ws" else 1) * int(v[:-1]) / 100 for v in re.findall(r"\d+[ewns]", i)]


def start(i):
    while pm.busy() >= pm.AT_ONCE:
        time.sleep(60)
    r = subprocess.run(["gh", "workflow", "run", "build-region.yml", "-R", pm.REPO, "-f", f"id={i}",
                        "-f", "bbox=" + ",".join(f"{v:g}" for v in bbox(i))], capture_output=True, text=True)
    print(i, "started" if r.returncode == 0 else r.stderr.strip()[-80:], flush=True)
    time.sleep(15)
    return r.returncode == 0


if __name__ == "__main__":
    assert bbox("7600e800n-7700e900n") == [76, 8, 77, 9] and bbox(pm.rid(-121.5, -8, -120, 40)) == [-121.5, -8, -120, 40]
    began = datetime.now(timezone.utc).isoformat()
    ids = sorted({i for i, _ in runs("success")})
    ids = [i for i in sys.argv[1:] if i in ids] + [i for i in ids if i not in sys.argv[1:]]
    done = set(DONE.read_text().split()) if DONE.exists() else set()
    print(len(ids), "regions,", len(ids) - len(done & set(ids)), "to start", flush=True)
    for i in ids:
        if i not in done and start(i):
            with DONE.open("a") as f:
                f.write(i + "\n")
    # One more try for the ones that failed this time (most failed because a download site was busy).
    while pm.busy():
        time.sleep(120)
    newer = lambda st: {i for i, t in runs(st) if t >= began}
    for i in sorted(newer("failure") - newer("success")):
        start(i)
    print("all started", flush=True)
