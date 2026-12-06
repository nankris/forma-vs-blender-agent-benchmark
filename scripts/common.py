"""Shared paths and task loading for the Forma vs Blender benchmark.

Task definitions (prompt, expected_bbox, ref_bpy) and the canonical Forma-Pipe scripts are read at
run time from the pinned, git-ignored clone in vendor-ref/ (GPL-3, never copied into this repo).
"""
from __future__ import annotations

import ast
import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor-ref" / "forma"
BENCH = VENDOR / "bench"
FORMA_BIN = VENDOR / "target" / "release" / "forma"
# macOS default; override with the BLENDER_BIN environment variable on other systems.
BLENDER_BIN = os.environ.get("BLENDER_BIN", "/Applications/Blender.app/Contents/MacOS/Blender")
REF_DIR = ROOT / "configs" / "ref"          # regenerated with the installed Blender
CORE6 = ["flange_plate", "pipe_tee", "beveled_enclosure", "hex_nut", "subdiv_mug", "pedestal_bowl"]
EXT6 = ["l_bracket", "slotted_block", "stepped_shaft", "table_frame", "arched_bridge", "chess_pawn"]  # Amendment 3
ALL12 = CORE6 + EXT6


def task_set(name: str) -> list[str]:
    return {"core6": CORE6, "ext6": EXT6, "all12": ALL12}[name]


FORMA_COMMIT = "bbd102391bb58932fdbcc3a5865486ccb5245487"


def load_authors_tasks():
    """Import the authors' bench/tasks.py (stdlib only) and return (TASK_BY_ID, HEADER_BPY, EXPORT_FOOTER)."""
    spec = importlib.util.spec_from_file_location("forma_bench_tasks", BENCH / "tasks.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["forma_bench_tasks"] = mod
    spec.loader.exec_module(mod)
    by_id = {t.id: t for t in mod.TASKS}
    return by_id, mod.HEADER_BPY, mod.EXPORT_FOOTER


def load_canonical_pipe_scripts() -> dict[str, str]:
    """Extract CANONICAL_PIPE_SCRIPTS from the authors' gate_verify.py without importing it."""
    tree = ast.parse((BENCH / "gate_verify.py").read_text())
    for node in tree.body:
        target = getattr(node, "target", None)
        if isinstance(node, ast.AnnAssign) and getattr(target, "id", "") == "CANONICAL_PIPE_SCRIPTS":
            return ast.literal_eval(node.value)
    raise RuntimeError("CANONICAL_PIPE_SCRIPTS not found")


def bpy_script(task_id: str, out_path: str) -> str:
    """Full bpy script exactly as the authors' harness composes it (OUT_PATH + HEADER + ref_bpy + FOOTER)."""
    by_id, header, footer = load_authors_tasks()
    return f"OUT_PATH = {str(out_path)!r}\n" + header + by_id[task_id].ref_bpy + footer
