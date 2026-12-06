"""Engine benchmark per the pre-registration (engine protocol + Amendment 1 B7).

Per task and backend: 3 discarded warm-up runs then 20 timed fresh-process runs. Backend/task order is
shuffled within every repetition (seed 0). Wall time = time.perf_counter() around subprocess.run (spawn
included). RSS is measured in a separate pass with /usr/bin/time -l (bytes on macOS). Writes raw JSONL.

usage: engine_bench.py --label primary|battery_lpm_prelim [--reps 20] [--warmup 3]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import common  # noqa: E402
import verify  # noqa: E402

TIME = "/usr/bin/time"


def sh(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def env_info() -> dict:
    batt = sh(["pmset", "-g", "batt"])
    pm = sh(["pmset", "-g"])
    lpm = re.search(r"lowpowermode\s+(\d)", pm)
    return {
        "time_iso": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "on_ac": "AC Power" in batt,
        "battery_line": batt.splitlines()[1].strip() if len(batt.splitlines()) > 1 else "",
        "low_power_mode": int(lpm.group(1)) if lpm else None,
        "therm": sh(["pmset", "-g", "therm"]),
        "macos": sh(["sw_vers", "-productVersion"]),
        "cpu": sh(["sysctl", "-n", "machdep.cpu.brand_string"]),
        "blender": sh([common.BLENDER_BIN, "--version"]).splitlines()[:2],
        "forma": sh([str(common.FORMA_BIN), "--version"]),
        "forma_commit": sh(["git", "-C", str(common.VENDOR), "rev-parse", "HEAD"]),
        "cargo": sh([str(Path.home() / ".cargo/bin/cargo"), "--version"]),
        "python": sys.version.split()[0],
    }


def forma_cmd(out: Path) -> list[str]:
    return [str(common.FORMA_BIN), "eval", "--strict", "--out", str(out)]


def blender_cmd(script: Path) -> list[str]:
    return [common.BLENDER_BIN, "--background", "--factory-startup", "--python", str(script)]


def run_once(backend: str, task: str, td: Path, forma_scripts: dict, bpy_files: dict) -> dict:
    out = td / f"{backend}_{task}.glb"
    out.unlink(missing_ok=True)
    t0 = time.perf_counter()
    if backend == "forma":
        r = subprocess.run(forma_cmd(out), input=forma_scripts[task], capture_output=True, text=True, timeout=60)
    else:
        r = subprocess.run(blender_cmd(bpy_files[task]), capture_output=True, text=True, timeout=120)
    ms = (time.perf_counter() - t0) * 1000.0
    ok = r.returncode == 0 and out.exists() and out.stat().st_size > 0
    return {"ms": ms, "ok": ok, "rc": r.returncode, "glb_bytes": out.stat().st_size if out.exists() else 0,
            "err": "" if ok else (r.stderr or r.stdout)[-300:]}


def rss_once(cmd: list[str], stdin: str | None) -> dict:
    r = subprocess.run([TIME, "-l"] + cmd, input=stdin, capture_output=True, text=True, timeout=120)
    txt = r.stderr
    mx = re.search(r"(\d+)\s+maximum resident set size", txt)
    pk = re.search(r"(\d+)\s+peak memory footprint", txt)
    return {"max_rss_bytes": int(mx.group(1)) if mx else None, "peak_footprint_bytes": int(pk.group(1)) if pk else None,
            "rc": r.returncode}


def process_tree_probe(cmd: list[str], stdin: str | None) -> dict:
    """Sample descendants of the launched process every 20 ms to see whether it forks children."""
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE if stdin else None, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, text=True)
    if stdin:
        p.stdin.write(stdin)
        p.stdin.close()
    max_desc = 0
    while p.poll() is None:
        out = sh(["ps", "-A", "-o", "pid=,ppid="])
        kids = {}
        for ln in out.splitlines():
            a, b = ln.split()
            kids.setdefault(int(b), []).append(int(a))
        stack, n = [p.pid], 0
        while stack:
            for c in kids.get(stack.pop(), []):
                n += 1
                stack.append(c)
        max_desc = max(max_desc, n)
        time.sleep(0.02)
    return {"max_descendants_seen": max_desc}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--reps", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=3)
    ap.add_argument("--rss-reps", type=int, default=5)
    ap.add_argument("--tasks", default="core6", choices=["core6", "all12"])
    args = ap.parse_args()

    out_dir = common.ROOT / "results" / "engine" / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    forma_scripts = common.load_canonical_pipe_scripts()
    tasks = common.task_set(args.tasks)
    with tempfile.TemporaryDirectory() as tdir:
        td = Path(tdir)
        bpy_files = {}
        for t in tasks:
            f = td / f"{t}.py"
            f.write_text(common.bpy_script(t, str(td / f"blender_{t}.glb")))
            bpy_files[t] = f
        empty_bpy = td / "pass.py"
        empty_bpy.write_text("pass\n")

        env_before = env_info()
        log = open(out_dir / "runs.jsonl", "w")
        rng = random.Random(0)
        combos = [(b, t) for t in tasks for b in ("forma", "blender")]
        for rep in range(args.warmup + args.reps):
            order = combos[:]
            rng.shuffle(order)
            for b, t in order:
                res = run_once(b, t, td, forma_scripts, bpy_files)
                res.update({"backend": b, "task": t, "rep": rep, "warmup": rep < args.warmup})
                log.write(json.dumps(res) + "\n")
            log.flush()
            print(f"rep {rep + 1}/{args.warmup + args.reps}", flush=True)

        # quality check on the last outputs of each backend/task (same files the timing produced)
        tasks_by_id, _, _ = common.load_authors_tasks()
        quality = {}
        for t in tasks:
            for b in ("forma", "blender"):
                p = td / f"{b}_{t}.glb"
                quality[f"{b}:{t}"] = verify.verify(p, common.REF_DIR / f"{t}.glb", tasks_by_id[t].expected_bbox) if p.exists() else None
        # RSS pass (separate from timing)
        rss = []
        for t in tasks:
            for b in ("forma", "blender"):
                for i in range(args.rss_reps):
                    out = td / f"rss_{b}_{t}.glb"
                    if b == "forma":
                        r = rss_once(forma_cmd(out), forma_scripts[t])
                    else:
                        r = rss_once(blender_cmd(bpy_files[t]), None)
                    r.update({"backend": b, "task": t, "workload": "task", "i": i})
                    rss.append(r)
        for i in range(args.rss_reps):
            rss.append({**rss_once(blender_cmd(empty_bpy), None), "backend": "blender", "task": "pass", "workload": "empty", "i": i})
            rss.append({**rss_once(forma_cmd(td / "e.glb"), "p = box(1, 1, 1)"), "backend": "forma", "task": "box1", "workload": "empty", "i": i})
        tree = {"blender_pass": process_tree_probe(blender_cmd(empty_bpy), None),
                "forma_flange": process_tree_probe(forma_cmd(td / "pt.glb"), forma_scripts["flange_plate"])}

    sizes = {
        "forma_binary_bytes": common.FORMA_BIN.stat().st_size,
        "blender_app_du_kb": int(sh(["du", "-sk", "/Applications/Blender.app"]).split()[0]),
        "blender_app_apparent_bytes": int(sh(["bash", "-c", "find /Applications/Blender.app -type f -print0 | xargs -0 stat -f%z | awk '{s+=$1} END {print s}'"])),
    }
    env_after = env_info()
    summary = {"label": args.label, "env_before": env_before, "env_after": env_after, "sizes": sizes, "rss": rss,
               "process_tree": tree, "quality": quality}
    (out_dir / "meta.json").write_text(json.dumps(summary, indent=1, default=float))
    print("done", out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
