"""Verifier validation gate (Amendment 1 B6), run before any agent episode.

(a) regenerate the 6 reference GLBs with the installed Blender and check each verifies against itself;
(b) build each canonical Forma-Pipe script with the native binary and check our verifier passes it 6/6;
(c) compare our verifier with the authors' verify_mesh on (a), (b) and deliberately broken meshes:
    pass/fail must agree and bbox_err, chamfer, iou agree (bbox_err and iou within 5% relative, chamfer within 10% because the authors' sampler is unseeded; abs 1e-4 floor).
Writes results/verifier_validation.json and exits non-zero on any disagreement. Never tunes thresholds.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).parent))
import common  # noqa: E402
import verify as ours  # noqa: E402

# the authors' verify.py, loaded from vendor-ref under another module name (never copied into this repo)
sys.path.insert(0, str(common.BENCH))
_spec = importlib.util.spec_from_file_location("authors_verify", common.BENCH / "verify.py")
authors = importlib.util.module_from_spec(_spec)
sys.modules["authors_verify"] = authors
_spec.loader.exec_module(authors)

ROOT = common.ROOT
TASKSET = common.CORE6
common.REF_DIR.mkdir(parents=True, exist_ok=True)


def regen_refs() -> dict:
    info = {}
    for tid in TASKSET:
        out = common.REF_DIR / f"{tid}.glb"
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write(common.bpy_script(tid, str(out)))
            sp = f.name
        t0 = time.perf_counter()
        r = subprocess.run([common.BLENDER_BIN, "--background", "--factory-startup", "--python", sp],
                           capture_output=True, text=True, timeout=60)
        info[tid] = {"rc": r.returncode, "ok": out.exists(), "sec": round(time.perf_counter() - t0, 2),
                     "bytes": out.stat().st_size if out.exists() else 0}
        Path(sp).unlink(missing_ok=True)
        if not out.exists():
            raise SystemExit(f"reference generation failed for {tid}: {r.stderr[-500:]}")
    return info


def build_forma(scripts: dict) -> dict:
    out_dir = ROOT / "scratch" / "forma_canonical"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for tid in TASKSET:
        p = out_dir / f"{tid}.glb"
        r = subprocess.run([str(common.FORMA_BIN), "eval", "--strict", "--out", str(p)], input=scripts[tid],
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0 or not p.exists():
            raise SystemExit(f"forma failed on {tid}: {r.stderr[-400:]}")
        paths[tid] = p
    return paths


def make_broken(src: Path, dst_dir: Path, tid: str) -> dict:
    """Six deterministic defects built from a good mesh."""
    m = ours.load_mesh(src)
    res = {}

    def save(name, mesh):
        p = dst_dir / f"{tid}__{name}.glb"
        mesh.export(str(p))
        res[name] = p

    h = m.copy()
    keep = np.ones(len(h.faces), bool)
    keep[np.argsort(h.triangles_center[:, 0])[:6]] = False        # remove 6 faces: a hole
    h.update_faces(keep)
    save("hole", h)
    s = m.copy()
    s.apply_scale(1.2)
    save("scaled_1p2", s)
    sh = m.copy()
    sh.apply_translation([0.5, 0.0, 0.0])
    save("shifted", sh)
    save("dup_shell", trimesh.util.concatenate([m.copy(), m.copy()]))
    fl = m.copy()
    fl.faces[0] = fl.faces[0][::-1]                                # one inconsistently wound face
    save("flipped_face", fl)
    cap = m.copy()
    z = cap.triangles_center[:, 2]
    keep = ~((cap.face_normals[:, 2] > 0.99) & (z >= z.max() - 1e-6))
    cap.update_faces(keep)
    save("missing_cap", cap)
    return res


def close(a, b, rel=0.05) -> bool:
    if a is None or b is None:
        return a == b
    return abs(a - b) <= max(1e-4, rel * max(abs(a), abs(b)))


def main() -> int:
    global TASKSET
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="core6", choices=["core6", "ext6"])
    ap.add_argument("--out", default=None)
    cli = ap.parse_args()
    TASKSET = common.task_set(cli.tasks)
    if cli.out is None:
        cli.out = "verifier_validation.json" if cli.tasks == "core6" else "verifier_validation_ext.json"
    tasks, _, _ = common.load_authors_tasks()
    canon = common.load_canonical_pipe_scripts()
    report = {"refs": regen_refs(), "cases": []}
    forma = build_forma(canon)
    broken_dir = ROOT / "scratch" / "broken"
    broken_dir.mkdir(parents=True, exist_ok=True)

    cases = []  # (kind, task, cand path, ref path, expect_pass or None for informational)
    for tid in TASKSET:
        ref = common.REF_DIR / f"{tid}.glb"
        cases.append(("ref_vs_self", tid, ref, ref, True))
        cases.append(("forma_canonical", tid, forma[tid], ref, True))  # compared on the Z-up normalised copy
        for name, p in make_broken(ref, broken_dir, tid).items():
            # flipped_face is informational: neither verifier checks winding consistency (watertight is
            # edge-count based), so a single flipped face is expected to pass both. Not a threshold change.
            cases.append((f"broken:{name}", tid, p, ref, None if name == "flipped_face" else False))

    bad = 0
    for kind, tid, cand, ref, expect in cases:
        bbox = tasks[tid].expected_bbox
        o = ours.verify(cand, ref, bbox)
        raw_authors = None
        cand_for_authors = cand
        if kind == "forma_canonical":
            # authors' verifier on the raw (Y-up stamped) GLB, reported as evidence of the axis issue
            raw_authors = bool(authors.verify_mesh(cand, ref, expected_bbox=bbox).passed)
            norm = ROOT / "scratch" / "forma_canonical" / f"{tid}_zup.glb"
            ours.load_mesh(cand).export(str(norm))
            cand_for_authors = norm
        a = authors.verify_mesh(cand_for_authors, ref, expected_bbox=bbox)
        row = {"kind": kind, "task": tid, "ours_pass": o["passed"], "authors_pass": bool(a.passed),
               "ours": {k: o.get(k) for k in ("bbox_err", "chamfer", "iou", "normal_cons", "nm_edges", "components")},
               "authors": {"bbox_err": a.bbox_err, "chamfer": a.chamfer, "iou": a.volumetric_iou,
                           "normal_cons": a.normal_consistency, "nm_edges": a.non_manifold_edges},
               "ours_reasons": o["fail_reasons"], "authors_reasons": list(a.fail_reasons),
               "authors_pass_on_raw_yup_glb": raw_authors}
        agree = (o["passed"] == bool(a.passed)
                 and close(o["bbox_err"], a.bbox_err) and close(o["chamfer"], a.chamfer, rel=0.10)
                 and close(o["iou"], a.volumetric_iou))
        row["agree"] = bool(agree)
        row["expected_pass"] = expect
        row["meets_expectation"] = True if expect is None else (o["passed"] == expect)
        if not agree or not row["meets_expectation"]:
            bad += 1
        report["cases"].append(row)

    shipped = {}  # authors' shipped reference vs our regenerated one (reported only)
    for tid in TASKSET:
        sp = common.BENCH / "ref_meshes" / f"{tid}.glb"
        r = ours.verify(sp, common.REF_DIR / f"{tid}.glb", tasks[tid].expected_bbox)
        shipped[tid] = {k: r.get(k) for k in ("passed", "chamfer", "iou", "bbox_err", "fail_reasons")}
    report["shipped_vs_regenerated_ref"] = shipped
    summ = {
        "n_cases": len(cases), "n_bad": bad,
        "ref_self_pass": sum(c["ours_pass"] for c in report["cases"] if c["kind"] == "ref_vs_self"),
        "forma_canonical_pass": sum(c["ours_pass"] for c in report["cases"] if c["kind"] == "forma_canonical"),
        "broken_rejected": sum(not c["ours_pass"] for c in report["cases"] if c["kind"].startswith("broken")),
        "broken_total": sum(c["kind"].startswith("broken") for c in report["cases"]),
        "agree_all": all(c["agree"] for c in report["cases"]),
        "authors_verifier_on_raw_forma_yup_glb_pass": sum(bool(c["authors_pass_on_raw_yup_glb"])
                                                          for c in report["cases"] if c["kind"] == "forma_canonical"),
        "flipped_face_passes_ours": sum(c["ours_pass"] for c in report["cases"] if c["kind"] == "broken:flipped_face"),
    }
    report["summary"] = summ
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / cli.out).write_text(json.dumps(report, indent=1, default=float))
    print(json.dumps(summ))
    for c in report["cases"]:
        if not c["agree"] or not c["meets_expectation"]:
            print("MISMATCH", c["kind"], c["task"], c["ours_pass"], c["authors_pass"], c["ours"], c["authors"],
                  c["ours_reasons"], c["authors_reasons"])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
