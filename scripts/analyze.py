"""Analysis per the pre-registration (Amendment 1 B2, B3). All numbers in results/summary.{json,md} and the
three PNG charts come from the raw JSONL files. Verdict thresholds are the ones fixed in Amendment 1 B3;
bootstrap = task-clustered, 10,000 resamples, seed 0.

usage: analyze.py [--engine-label primary] [--agent-dir results/agent]
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import statistics as st
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
import common  # noqa: E402

ROOT = common.ROOT
TASKS = common.CORE6
MAXREP = 3
SUF = ""
B = 10_000

CLAIMS = {  # claimed value, holds threshold (Amendment 1 B3)
    "E1": {"claimed": 77.0, "holds": 38.5, "kind": "ratio"},
    "E2": {"claimed": 16.0, "holds": 8.0, "kind": "ratio"},
    "E3": {"claimed": 530.0, "holds": 265.0, "kind": "ratio"},
    "A1": {"claimed": 3.49, "holds": 1.745, "kind": "ratio"},
    "A2": {"claimed": 16.4, "holds": 8.2, "kind": "gap_pp"},
    "A3": {"claimed": 12.0, "holds": 6.0, "kind": "gap_pp"},
}


def verdict(cid: str, est: float, ci: tuple | None) -> dict:
    c = CLAIMS[cid]
    null = 1.0 if c["kind"] == "ratio" else 0.0
    if est >= c["holds"] and est > null:
        v = "holds"
    elif est > null:
        v = "directionally holds"
    else:
        v = "fails"
    incon = bool(ci and ci[0] <= null <= ci[1])
    return {"claim": cid, "claimed": c["claimed"], "holds_threshold": c["holds"], "estimate": est,
            "ci95": list(ci) if ci else None, "verdict": v, "inconclusive": incon}


def boot_ci(stat_fn, n_clusters: int, seed: int = 0) -> tuple | None:
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(B):
        idx = rng.integers(0, n_clusters, n_clusters)
        try:
            vals.append(stat_fn(idx))
        except (ZeroDivisionError, ValueError):
            continue
    vals = [v for v in vals if v is not None and math.isfinite(v)]
    if len(vals) < B * 0.9:
        return None
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def wilson(k: int, n: int, z: float = 1.96) -> tuple:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


# ------------------------------------------------------------------ engine
def engine(label: str) -> dict | None:
    d = ROOT / "results" / "engine" / label
    if not (d / "meta.json").exists():
        return None
    rows = [json.loads(x) for x in (d / "runs.jsonl").read_text().splitlines() if x.strip()]
    meta = json.loads((d / "meta.json").read_text())
    ms = collections.defaultdict(list)
    fails = 0
    for r in rows:
        if r["warmup"]:
            continue
        if not r["ok"]:
            fails += 1
            continue
        ms[(r["task"], r["backend"])].append(r["ms"])
    per_task = {}
    for t in TASKS:
        f, b = ms[(t, "forma")], ms[(t, "blender")]
        q = lambda v: [float(np.percentile(v, p)) for p in (25, 50, 75)]
        per_task[t] = {"forma_ms": q(f), "blender_ms": q(b), "n_forma": len(f), "n_blender": len(b),
                       "ratio": st.median(b) / st.median(f)}
    ratios = np.array([per_task[t]["ratio"] for t in TASKS])
    e1 = float(np.median(ratios))
    e1_ci = boot_ci(lambda idx: float(np.median(ratios[idx])), len(TASKS))

    rss = collections.defaultdict(list)
    for r in meta["rss"]:
        if r["max_rss_bytes"]:
            rss[(r["backend"], r["workload"], r["task"])].append(r["max_rss_bytes"] / 2 ** 20)
    rss_task = {t: {"forma_mib": st.median(rss[("forma", "task", t)]), "blender_mib": st.median(rss[("blender", "task", t)])}
                for t in TASKS}
    rr = np.array([rss_task[t]["blender_mib"] / rss_task[t]["forma_mib"] for t in TASKS])
    e2 = float(np.median(rr))
    e2_ci = boot_ci(lambda idx: float(np.median(rr[idx])), len(TASKS))
    empty_b = st.median(rss[("blender", "empty", "pass")])
    empty_f = st.median(rss[("forma", "empty", "box1")])
    foot = collections.defaultdict(list)
    for r in meta["rss"]:
        if r["peak_footprint_bytes"]:
            foot[(r["backend"], r["workload"])].append(r["peak_footprint_bytes"] / 2 ** 20)
    sizes = meta["sizes"]
    e3 = sizes["blender_app_du_kb"] * 1024 / sizes["forma_binary_bytes"]
    q = meta["quality"]
    return {
        "label": label, "env_before": meta["env_before"], "env_after": meta["env_after"],
        "primary_conditions_met": bool(meta["env_before"]["on_ac"] and meta["env_before"]["low_power_mode"] == 0),
        "failed_runs_excluded": fails, "per_task_time": per_task,
        "E1": verdict("E1", e1, e1_ci), "E2": verdict("E2", e2, e2_ci),
        "E2_detail": {"per_task_mib": rss_task, "empty_blender_mib": empty_b, "empty_forma_mib": empty_f,
                      "ratio_empty_script": empty_b / empty_f,
                      "peak_footprint_mib_median": {f"{k[0]}:{k[1]}": st.median(v) for k, v in foot.items()}},
        "E3": verdict("E3", e3, None),
        "E3_detail": {**sizes, "blender_app_apparent_over_forma": sizes["blender_app_apparent_bytes"] / sizes["forma_binary_bytes"]},
        "process_tree": meta["process_tree"],
        "output_quality": {"passed": sum(1 for k, v in q.items() if v and v["passed"] and k.split(":")[1] in TASKS),
                          "total": sum(1 for k in q if k.split(":")[1] in TASKS)},
    }


# ------------------------------------------------------------------ agent
def agent(agent_dir: str) -> dict | None:
    p = ROOT / agent_dir / "episodes.jsonl"
    if not p.exists():
        return None
    eps = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    eps = [e for e in eps if e["task"] in TASKS and e["rep"] <= MAXREP]
    ok = [e for e in eps if e["status"] == "ok"]
    primary = [e for e in ok if e["served_designated"]]
    appendix = [e for e in ok if not e["served_designated"]]
    infra = [e for e in eps if e["status"] != "ok"]
    out = {"n_episodes_logged": len(eps), "n_ok": len(ok), "n_primary": len(primary), "n_fallback_appendix": len(appendix),
           "n_infra_fail": len(infra)}

    def sel(model=None, backend=None, task=None, src=primary):
        return [e for e in src if (model is None or e["model"] == model) and (backend is None or e["backend"] == backend)
                and (task is None or e["task"] == task)]

    def rate(es, key):
        return sum(1 for e in es if e[key]) / len(es) if es else float("nan")

    def gap_stat(model, key, idx):
        ts = [TASKS[i] for i in idx]
        f = [e for t in ts for e in sel(model, "pipe", t)]
        b = [e for t in ts for e in sel(model, "bpy", t)]
        return 100.0 * (rate(f, key) - rate(b, key))

    def tok_stat(model, key, idx):
        ts = [TASKS[i] for i in idx]
        num = sum(e[key] or 0 for t in ts for e in sel(model, "bpy", t))
        den = sum(e[key] or 0 for t in ts for e in sel(model, "pipe", t))
        return num / den

    res = {}
    for model in (None, "haiku", "neon"):
        name = model or "pooled"
        r = {}
        for key, cid in (("passed", "A2"), ("pass_at_1", "A3")):
            f, b = sel(model, "pipe"), sel(model, "bpy")
            if not f or not b:
                continue
            est = 100.0 * (rate(f, key) - rate(b, key))
            ci = boot_ci(lambda idx: gap_stat(model, key, idx), len(TASKS))
            r[cid] = {**verdict(cid, est, ci),
                      "forma_rate": rate(f, key), "bpy_rate": rate(b, key),
                      "forma_wilson95": wilson(sum(e[key] for e in f), len(f)),
                      "bpy_wilson95": wilson(sum(e[key] for e in b), len(b)), "n_forma": len(f), "n_bpy": len(b)}
        f, b = sel(model, "pipe"), sel(model, "bpy")
        if f and b:
            est = sum(e["m1_tokens_total"] for e in b) / sum(e["m1_tokens_total"] for e in f)
            ci = boot_ci(lambda idx: tok_stat(model, "m1_tokens_total", idx), len(TASKS))
            r["A1_M1"] = verdict("A1", est, ci)
            m2f = [e["m2_tokens_total"] for e in f]
            m2b = [e["m2_tokens_total"] for e in b]
            if all(v is not None for v in m2f + m2b) and sum(m2f) > 0:
                r["A1_M2_robustness"] = {"ratio": sum(m2b) / sum(m2f),
                                         "ci95": boot_ci(lambda idx: tok_stat(model, "m2_tokens_total", idx), len(TASKS))}
            per_task = {}
            for t in TASKS:
                tf, tb = sel(model, "pipe", t), sel(model, "bpy", t)
                if tf and tb and sum(e["m1_tokens_total"] for e in tf):
                    per_task[t] = sum(e["m1_tokens_total"] for e in tb) / sum(e["m1_tokens_total"] for e in tf)
            r["A1_per_task_ratio_M1"] = per_task
            if per_task:
                r["A1_mean_of_task_ratios"] = float(np.mean(list(per_task.values())))
                r["A1_max_task_ratio"] = float(max(per_task.values()))
            # both-passed subset
            both = [t for t in TASKS if all(e["passed"] for e in sel(model, "pipe", t) + sel(model, "bpy", t))
                    and sel(model, "pipe", t) and sel(model, "bpy", t)]
            if both:
                nb = sum(e["m1_tokens_total"] for t in both for e in sel(model, "bpy", t))
                nf = sum(e["m1_tokens_total"] for t in both for e in sel(model, "pipe", t))
                r["A1_both_passed_tasks_M1"] = {"tasks": both, "ratio": nb / nf}
            # secondary: any-of-3 at turn 1 per cell; single-mesh strict
            def cell_any(es):
                c = collections.defaultdict(bool)
                for e in es:
                    c[(e["model"], e["task"])] |= e["pass_at_1"]
                return sum(c.values()), len(c)
            r["secondary_any_of_3_turn1_cells"] = {"forma": cell_any(f), "bpy": cell_any(b)}
            r["secondary_single_mesh_final_pass"] = {
                "forma": sum(1 for e in f if e["passed"] and e["single_mesh_final"]) / len(f),
                "bpy": sum(1 for e in b if e["passed"] and e["single_mesh_final"]) / len(b)}
            r["mean_turns"] = {"forma": st.mean(e["turns_used"] for e in f), "bpy": st.mean(e["turns_used"] for e in b)}
        res[name] = r
    out["claims"] = res
    # agy tool-use sensitivity
    neon_tool = [e for e in sel("neon") if e["tool_use_any"]]
    out["agy_tool_use_episodes"] = len(neon_tool)
    if neon_tool:
        keep = [e for e in sel("neon") if not e["tool_use_any"]]
        out["agy_sensitivity_without_tool_use"] = {
            "A3_gap_pp": 100 * (rate([e for e in keep if e["backend"] == "pipe"], "pass_at_1") - rate([e for e in keep if e["backend"] == "bpy"], "pass_at_1")),
            "n": len(keep)}
    out["fallback_appendix_episode_keys"] = [(e["model"], e["backend"], e["task"], e["rep"], e["served_models"]) for e in appendix]
    out["infra_failures"] = [(e["model"], e["backend"], e["task"], e["rep"], (e["infra_error"] or "")[:80]) for e in infra]
    return out


# ------------------------------------------------------------------ outputs
def charts(eng: dict | None, ag: dict | None) -> None:
    out = ROOT / "results"
    if eng:
        fig, ax = plt.subplots(1, 2, figsize=(11, 4))
        x = np.arange(len(TASKS))
        w = 0.38
        ax[0].bar(x - w / 2, [eng["per_task_time"][t]["forma_ms"][1] for t in TASKS], w, label="Forma")
        ax[0].bar(x + w / 2, [eng["per_task_time"][t]["blender_ms"][1] for t in TASKS], w, label="Blender bpy")
        ax[0].set_yscale("log"); ax[0].set_xticks(x); ax[0].set_xticklabels(TASKS, rotation=30, ha="right")
        ax[0].set_ylabel("median wall ms (log)"); ax[0].set_title("Fresh-process eval + GLB export"); ax[0].legend()
        ax[1].bar(x - w / 2, [eng["E2_detail"]["per_task_mib"][t]["forma_mib"] for t in TASKS], w, label="Forma")
        ax[1].bar(x + w / 2, [eng["E2_detail"]["per_task_mib"][t]["blender_mib"] for t in TASKS], w, label="Blender bpy")
        ax[1].set_yscale("log"); ax[1].set_xticks(x); ax[1].set_xticklabels(TASKS, rotation=30, ha="right")
        ax[1].set_ylabel("peak RSS MiB (log)"); ax[1].set_title("Peak RSS"); ax[1].legend()
        fig.suptitle(f"Engine ({eng['label']}; AC+LPM-off conditions met: {eng['primary_conditions_met']})", fontsize=9)
        fig.tight_layout(); fig.savefig(out / f"chart_engine{SUF}.png", dpi=130); plt.close(fig)
    if ag:
        fig, ax = plt.subplots(figsize=(7, 4))
        names = [n for n in ("haiku", "neon", "pooled") if "A1_per_task_ratio_M1" in ag["claims"].get(n, {})]
        for i, n in enumerate(names):
            pt = ag["claims"][n]["A1_per_task_ratio_M1"]
            ax.bar(np.arange(len(TASKS)) + (i - 1) * 0.27, [pt.get(t, 0) for t in TASKS], 0.27, label=n)
        ax.axhline(1, color="k", lw=0.7); ax.axhline(3.49, color="r", ls="--", lw=0.8, label="claimed 3.49x")
        ax.set_xticks(range(len(TASKS))); ax.set_xticklabels(TASKS, rotation=30, ha="right")
        ax.set_ylabel("bpy / Forma reply tokens (M1)"); ax.set_title("Token ratio per task"); ax.legend()
        fig.tight_layout(); fig.savefig(out / f"chart_tokens{SUF}.png", dpi=130); plt.close(fig)
        fig, ax = plt.subplots(figsize=(7, 4))
        labels, vals, errs = [], [], []
        for n in ("haiku", "neon", "pooled"):
            for cid, nm in (("A3", "turn-1"), ("A2", "by turn 3")):
                c = ag["claims"].get(n, {}).get(cid)
                if not c:
                    continue
                for be, key, w95 in (("Forma", "forma_rate", "forma_wilson95"), ("bpy", "bpy_rate", "bpy_wilson95")):
                    labels.append(f"{n}\n{nm}\n{be}"); vals.append(c[key] * 100)
                    lo, hi = c[w95]; errs.append([c[key] * 100 - lo * 100, hi * 100 - c[key] * 100])
        if vals:
            ax.bar(range(len(vals)), vals, yerr=np.clip(np.array(errs).T, 0, None), capsize=3,  # clip: float rounding gives -1e-14 at rate 1.0
                   color=["tab:blue", "tab:orange"] * (len(vals) // 2))
            ax.set_xticks(range(len(vals))); ax.set_xticklabels(labels, fontsize=6)
            ax.set_ylabel("episode pass rate % (Wilson 95%, display only)"); ax.set_ylim(0, 105)
            ax.set_title("Pass rates (blue Forma, orange bpy)")
            fig.tight_layout(); fig.savefig(out / f"chart_pass_rates{SUF}.png", dpi=130)
        plt.close(fig)


def md(eng: dict | None, ag: dict | None, summary: dict) -> str:
    L = ["# Summary (generated by scripts/analyze.py from raw JSONL)", ""]
    L.append(f"Verdict rule: Amendment 1 B3. 'inconclusive' = 95% task-clustered bootstrap CI includes the null. Descriptive, six claims, {len(TASKS)} tasks, reps <= {MAXREP}, no multiplicity correction.")
    L.append("")
    L.append("| Claim | Claimed | Holds if | Our estimate | 95% CI | Verdict |")
    L.append("|---|---|---|---|---|---|")
    rows = []
    if eng:
        rows += [eng["E1"], eng["E2"], eng["E3"]]
    if ag:
        for cid, key in (("A1", "A1_M1"), ("A2", "A2"), ("A3", "A3")):
            v = ag["claims"].get("pooled", {}).get(key)
            if v:
                rows.append(v)
    for v in rows:
        ci = f"{v['ci95'][0]:.2f} to {v['ci95'][1]:.2f}" if v["ci95"] else "n/a"
        flag = v["verdict"] + (", inconclusive" if v["inconclusive"] else "")
        L.append(f"| {v['claim']} | {v['claimed']} | >= {v['holds_threshold']} | {v['estimate']:.2f} | {ci} | {flag} |")
    if eng:
        L += ["", f"Engine run label `{eng['label']}`; primary conditions (AC power, Low Power Mode off) met: **{eng['primary_conditions_met']}**."]
    L += ["", "```json", json.dumps(summary, indent=1, default=float)[:20000], "```"]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine-label", default="primary")
    ap.add_argument("--agent-dir", default="results/agent")
    ap.add_argument("--tier", type=int, default=1, choices=[1, 2],
                    help="1 = original 6 tasks x reps<=3 (Amendment 1); 2 = extended 12 tasks x reps<=5 (Amendment 3)")
    a = ap.parse_args()
    global TASKS, MAXREP, SUF
    if a.tier == 2:
        TASKS, MAXREP, SUF = common.ALL12, 5, "_tier2"
    eng = engine(a.engine_label)
    ag = agent(a.agent_dir)
    summary = {"engine": eng, "agent": ag}
    (ROOT / "results" / f"summary{SUF}.json").write_text(json.dumps(summary, indent=1, default=float))
    (ROOT / "results" / f"summary{SUF}.md").write_text(md(eng, ag, summary))
    charts(eng, ag)
    print(f"wrote results/summary{SUF}.json, summary{SUF}.md, charts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
