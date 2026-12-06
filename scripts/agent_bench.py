"""Agent benchmark per the pre-registration (Amendment 1 B1, B2, B4, B5).

Episode = up to 3 turns with the authors' feedback wording; fresh context per episode; two models in
parallel worker threads; resumable (episodes keyed by model/backend/task/rep are appended to a JSONL and
skipped on restart). Every turn logs the served model, tiktoken o200k count of the full reply (M1), provider
output tokens (M2) where the CLI reports them, tool-use detection (agy), the extracted code and the verifier result.

usage: agent_bench.py --out results/agent [--models haiku,neon] [--reps 3] [--tasks a,b] [--backends bpy,pipe]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import tiktoken

sys.path.insert(0, str(Path(__file__).parent))
import common  # noqa: E402
import verify  # noqa: E402

ENC = tiktoken.get_encoding("o200k_base")
CFG = common.ROOT / "configs"
EXEC_LOCK = threading.Lock()   # one Blender/Forma/verifier job at a time
WRITE_LOCK = threading.Lock()
MAX_TURNS = 3
TASKS_BY_ID, _, _ = common.load_authors_tasks()

MODELS = {
    "haiku": {"kind": "claude", "designated": "claude-haiku-5-5"},
    "neon": {"kind": "agy", "designated": "gemini-4-neon-high"},
}


# ---------------------------------------------------------------- model calls
def call_claude(system: str, user: str, state: dict, workdir: Path) -> dict:
    cmd = ["claude", "-p", user, "--model", "haiku", "--tools", "", "--system-prompt", system,
           "--output-format", "json", "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands"]
    if state.get("session_id"):
        cmd += ["--resume", state["session_id"]]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=workdir, timeout=900, stdin=subprocess.DEVNULL)
    dt = time.time() - t0
    try:
        d = json.loads(r.stdout)
    except Exception:
        return {"ok": False, "error": f"rc={r.returncode} stdout={r.stdout[-300:]} stderr={r.stderr[-300:]}", "secs": dt}
    if d.get("is_error"):
        return {"ok": False, "error": str(d.get("result"))[:300], "secs": dt, "rate_limited": "limit" in str(d.get("result")).lower()}
    state["session_id"] = d.get("session_id")
    served = sorted((d.get("modelUsage") or {}).keys())
    return {"ok": True, "reply": d.get("result") or "", "served": served, "secs": dt,
            "provider_output_tokens": (d.get("usage") or {}).get("output_tokens"),
            "provider_usage": d.get("usage"), "tool_use": False}


def call_agy(system: str, user: str, state: dict, workdir: Path) -> dict:
    model = "gemini-4-neon-high"
    if state.get("conversation_id"):
        prompt = user
        cmd = ["agy", "-p", prompt, "--model", model, "--output-format", "stream-json", "--sandbox",
               "--conversation", state["conversation_id"]]
    else:
        prompt = f"[SYSTEM]\n{system}\n\n[USER]\n{user}"
        cmd = ["agy", "-p", prompt, "--model", model, "--output-format", "stream-json", "--sandbox"]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=workdir, timeout=1500, stdin=subprocess.DEVNULL)
    dt = time.time() - t0
    result, init, tool_use, step_types, tool_events = None, None, False, set(), []
    for ln in r.stdout.splitlines():
        try:
            d = json.loads(ln)
        except Exception:
            continue
        if d.get("event") == "init":
            init = d.get("init", {})
            state["conversation_id"] = d.get("conversation_id") or state.get("conversation_id")
        elif d.get("event") == "step_update":
            st = d["step_update"].get("step_type")
            step_types.add(st)
            if st not in ("user_input", "agent_response", None):
                tool_use = True
                tool_events.append(json.dumps(d["step_update"])[:800])
        elif d.get("event") == "result":
            result = d["result"]
    if not result or result.get("status") != "SUCCESS":
        return {"ok": False, "error": f"rc={r.returncode} {(r.stdout[-300:] + r.stderr[-300:])}", "secs": dt,
                "rate_limited": bool(re.search(r"quota|rate|limit|exhaust", r.stdout + r.stderr, re.I))}
    state["conversation_id"] = result.get("conversation_id") or state.get("conversation_id")
    return {"ok": True, "reply": result.get("response") or "", "served": [(init or {}).get("model", "unknown")],
            "secs": dt, "provider_output_tokens": (result.get("usage") or {}).get("output_tokens"),
            "provider_usage": result.get("usage"), "tool_use": tool_use, "step_types": sorted(x for x in step_types if x), "tool_events": tool_events[:10]}


CALLERS = {"claude": call_claude, "agy": call_agy}


# ---------------------------------------------------------------- execution + feedback (authors' wording)
def extract_python(text: str) -> str:
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else text.strip()


def extract_code(text: str) -> str:
    m = re.search(r"```[a-zA-Z0-9_-]*\s*\n(.*?)```", text, re.DOTALL)
    return m.group(1).strip() if m else text.strip()


def run_bpy(code: str, out: Path) -> tuple[bool, str, float]:
    full = f"OUT_PATH = {str(out)!r}\n" + code + "\n"
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(full)
        sp = f.name
    t0 = time.perf_counter()
    try:
        r = subprocess.run([common.BLENDER_BIN, "--background", "--factory-startup", "--python-exit-code", "1",
                            "--python", sp], capture_output=True, text=True, timeout=30)
        ok = r.returncode == 0 and out.exists() and out.stat().st_size > 0
        diag = (r.stderr or "") + "\n" + (r.stdout or "")
        lines = [ln for ln in diag.splitlines() if ln.strip() and not ln.startswith("Blender ")]
        return ok, "\n".join(lines[-25:]), (time.perf_counter() - t0) * 1000
    except subprocess.TimeoutExpired:
        return False, "ERROR: Blender execution timed out after 30s", 30000.0
    finally:
        Path(sp).unlink(missing_ok=True)


def run_pipe(code: str, out: Path) -> tuple[bool, str, float]:
    t0 = time.perf_counter()
    try:
        r = subprocess.run([str(common.FORMA_BIN), "eval", "--dialect", "pipe", "--out", str(out)], input=code,
                           capture_output=True, text=True, timeout=15)
        ok = r.returncode == 0 and out.exists() and out.stat().st_size > 0
        o, e = (r.stdout or "").strip(), (r.stderr or "").strip()
        return ok, (o if ok else (e or o or "unknown forma error")), (time.perf_counter() - t0) * 1000
    except subprocess.TimeoutExpired:
        return False, "ERR: forma execution timed out after 15s", 15000.0


def feedback(backend: str, exec_ok: bool, diag: str, vr: dict | None, empty: bool) -> str:
    if empty:
        return "Empty or missing reply. Output ONLY the corrected code block."   # declared deviation (Amendment 1)
    if backend == "bpy":
        if not exec_ok:
            return f"Blender error or missing GLB:\n{diag[-900:]}\nFix and output ONLY the corrected ```python``` block."
        r = ", ".join(vr["fail_reasons"])
        bb = [round(x, 3) for x in vr["bbox_min"]], [round(x, 3) for x in vr["bbox_max"]]
        return (f"Mesh failed checks ({r}): watertight={vr['watertight']}, NM={vr['nm_edges']}, "
                f"bbox=({bb[0]}..{bb[1]}), vol={vr['volume']:.3f}. Fix and output ONLY the corrected ```python``` block.")
    if not exec_ok:
        return f"Forma error (rolled back):\n{diag}\nFix and output ONLY the corrected ```pipe``` block."
    return f"Forma state:\n{diag}\nFailed target check: {', '.join(vr['fail_reasons'])}. Fix and output ONLY the corrected ```pipe``` block."


# ---------------------------------------------------------------- episode
def run_episode(model: str, backend: str, task: str, rep: int, prompts: dict, systems: dict) -> dict:
    spec = MODELS[model]
    caller = CALLERS[spec["kind"]]
    system = systems[backend]
    user = prompts[task]
    state: dict = {}
    turns = []
    passed_turn = None
    infra = None
    with tempfile.TemporaryDirectory(dir=Path(tempfile.gettempdir())) as td:
        workdir = Path(td)
        glb_dir = workdir / "out"
        glb_dir.mkdir()
        msg = user
        for turn in range(1, MAX_TURNS + 1):
            res = None
            for attempt in range(2):
                try:
                    res = caller(system, msg, state, workdir)
                except subprocess.TimeoutExpired:
                    res = {"ok": False, "error": "timeout", "secs": 0}
                if res["ok"]:
                    break
                time.sleep(60)
            if not res or not res["ok"]:
                infra = (res or {}).get("error", "unknown")
                turns.append({"turn": turn, "infra_fail": infra, "rate_limited": (res or {}).get("rate_limited")})
                break
            reply = res["reply"]
            empty = not reply.strip()
            code = extract_python(reply) if backend == "bpy" else extract_code(reply)
            out = glb_dir / f"{task}_t{turn}.glb"
            with EXEC_LOCK:
                if empty:
                    ok, diag, ms = False, "", 0.0
                else:
                    ok, diag, ms = (run_bpy if backend == "bpy" else run_pipe)(code, out)
                vr = verify.verify(out, common.REF_DIR / f"{task}.glb", TASKS_BY_ID[task].expected_bbox) if ok else None
            turns.append({
                "turn": turn, "served": res["served"], "secs": round(res["secs"], 1), "reply": reply,
                "code": code, "m1_tokens_reply": len(ENC.encode(reply)), "m2_provider_output_tokens": res.get("provider_output_tokens"),
                "provider_usage": res.get("provider_usage"), "tool_use": res.get("tool_use"), "step_types": res.get("step_types"),
                "tool_events": res.get("tool_events"),
                "empty_reply": empty, "exec_ok": ok, "exec_ms": round(ms, 1), "diag": diag[-900:], "verify": vr,
            })
            if vr and vr["passed"]:
                passed_turn = turn
                break
            msg = feedback(backend, ok, diag, vr, empty)
    served_all = sorted({s for t in turns for s in (t.get("served") or [])})
    return {
        "model": model, "designated": spec["designated"], "backend": backend, "task": task, "rep": rep,
        "status": "infra_fail" if infra else "ok", "infra_error": infra, "passed": passed_turn is not None,
        "pass_at_1": passed_turn == 1, "passed_turn": passed_turn, "turns_used": len([t for t in turns if "infra_fail" not in t]),
        "served_models": served_all, "served_designated": served_all == [spec["designated"]],
        "m1_tokens_total": sum(t.get("m1_tokens_reply", 0) for t in turns),
        "m2_tokens_total": (sum(t["m2_provider_output_tokens"] for t in turns if t.get("m2_provider_output_tokens") is not None)
                            if all(t.get("m2_provider_output_tokens") is not None for t in turns if "infra_fail" not in t) else None),
        "tool_use_any": any(t.get("tool_use") for t in turns), "turns": turns,
        "single_mesh_final": bool((turns[-1].get("verify") or {}).get("single_mesh")) if turns and turns[-1].get("verify") else False,
        "time_iso": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


def worker(model: str, jobs: list, out_file: Path, prompts: dict, systems: dict, stop: threading.Event) -> None:
    for backend, task, rep in jobs:
        if stop.is_set():
            return
        ep = run_episode(model, backend, task, rep, prompts, systems)
        with WRITE_LOCK:
            with open(out_file, "a") as fh:
                fh.write(json.dumps(ep, default=float) + "\n")
        print(f"[{model}] {backend:4s} {task:18s} rep{rep} -> {ep['status']} passed={ep['passed']} turns={ep['turns_used']} "
              f"m1={ep['m1_tokens_total']} served={ep['served_models']}", flush=True)
        if ep["status"] == "infra_fail":
            print(f"[{model}] infra fail, pausing this worker 10 min: {ep['infra_error'][:120]}", flush=True)
            time.sleep(600)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--models", default="haiku,neon")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--tasks", default="core6", help="core6 | all12 | comma list")
    ap.add_argument("--backends", default="bpy,pipe")
    args = ap.parse_args()

    manifest = json.loads((CFG / "manifest.json").read_text())
    systems = {"bpy": (CFG / "system_bpy.txt").read_text(), "pipe": (CFG / "system_pipe.txt").read_text()}
    prompts = json.loads((CFG / "task_prompts.json").read_text())
    ext_p = CFG / "task_prompts_ext.json"
    if ext_p.exists():
        man_ext = json.loads((CFG / "manifest_ext.json").read_text())
        import hashlib as _h
        assert _h.sha256(ext_p.read_text().encode()).hexdigest() == man_ext["sha256"]["task_prompts"], "ext task prompts drifted"
        prompts.update(json.loads(ext_p.read_text()))
    task_list = common.task_set(args.tasks) if args.tasks in ("core6", "all12") else args.tasks.split(",")
    assert all(t in prompts for t in task_list), "missing frozen prompt for a requested task"
    import hashlib
    assert hashlib.sha256(systems["bpy"].encode()).hexdigest() == manifest["sha256"]["system_bpy"], "bpy prompt drifted"
    assert hashlib.sha256(systems["pipe"].encode()).hexdigest() == manifest["sha256"]["system_pipe"], "pipe prompt drifted"

    out_dir = common.ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "episodes.jsonl"
    done = set()
    if out_file.exists():
        for ln in out_file.read_text().splitlines():
            e = json.loads(ln)
            if e["status"] == "ok":
                done.add((e["model"], e["backend"], e["task"], e["rep"]))
    stop = threading.Event()
    threads = []
    for m in args.models.split(","):
        jobs = [(b, t, r) for r in range(1, args.reps + 1) for t in task_list for b in args.backends.split(",")
                if (m, b, t, r) not in done]
        print(f"{m}: {len(jobs)} episodes to run ({len(done)} already done overall)", flush=True)
        th = threading.Thread(target=worker, args=(m, jobs, out_file, prompts, systems, stop), daemon=True)
        th.start()
        threads.append(th)
    try:
        for th in threads:
            th.join()
    except KeyboardInterrupt:
        stop.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
