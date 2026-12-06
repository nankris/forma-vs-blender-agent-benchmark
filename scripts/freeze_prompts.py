"""Freeze system prompts and task prompts into configs/ with SHA-256 (Amendment 1 B4).

bpy system prompt = authors' SYSTEM_PROMPT_BPY, verbatim (read from vendor-ref by AST). Pipe system prompt =
the authors' get_system_prompt('pipe') construction applied to `forma spec --dialect pipe` of the binary we built.
Task prompts = authors' TaskSpec.prompt. The prompt texts are regenerated from the pinned vendor-ref and are
git-ignored (GPL source stays out of this repo); configs/manifest.json holds the SHA-256 hashes and the overlap
report between `forma spec` and the canonical scripts.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import common  # noqa: E402

CFG = common.ROOT / "configs"


def authors_bpy_prompt() -> str:
    tree = ast.parse((common.BENCH / "eval_baseline.py").read_text())
    for n in tree.body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "SYSTEM_PROMPT_BPY":
            return ast.literal_eval(n.value)
    raise RuntimeError("SYSTEM_PROMPT_BPY not found")


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def main() -> None:
    ext = "--ext" in sys.argv
    CFG.mkdir(exist_ok=True)
    tasks, _, _ = common.load_authors_tasks()
    spec = subprocess.run([str(common.FORMA_BIN), "spec", "--dialect", "pipe"], capture_output=True, text=True,
                          check=True).stdout.strip()
    pipe_sys = (f"You are a 3D modeling agent using the `pipe` notation below.\n{spec}\n"
                f"Output ONLY a single fenced code block ```pipe ... ``` with no prose outside it.")
    bpy_sys = authors_bpy_prompt()
    taskset = common.EXT6 if ext else common.CORE6
    prompts = {t: tasks[t].prompt for t in taskset}
    prompts_txt = json.dumps(prompts, indent=1)
    if ext:
        old = json.loads((CFG / "manifest.json").read_text())["sha256"]
        assert sha(bpy_sys) == old["system_bpy"] and sha(pipe_sys) == old["system_pipe"], "system prompts differ from frozen ones"
        (CFG / "task_prompts_ext.json").write_text(prompts_txt)
    else:
        (CFG / "system_bpy.txt").write_text(bpy_sys)
        (CFG / "system_pipe.txt").write_text(pipe_sys)
        (CFG / "task_prompts.json").write_text(prompts_txt)
    canon = common.load_canonical_pipe_scripts()

    def calls(s: str) -> set:
        return set(re.findall(r"[a-z_0-9]+\([^()]*\)", s))

    spec_calls = calls(spec)
    overlap = {t: sorted(c for c in calls(canon[t]) if c in spec_calls) for t in taskset}

    def norm(s: str) -> str:
        return re.sub(r"\s+", "", s)

    full = {t: norm(canon[t]) in norm(spec) for t in taskset}
    manifest = {
        "forma_commit": common.FORMA_COMMIT,
        "sha256": {"system_bpy": sha(bpy_sys), "system_pipe": sha(pipe_sys), "task_prompts": sha(prompts_txt)},
        "spec_chars": len(spec),
        "spec_contains_full_canonical_script": full,
        "spec_call_overlap_with_canonical": overlap,
    }
    mpath = CFG / ("manifest_ext.json" if ext else "manifest.json")
    if mpath.exists() and "--force" not in sys.argv:
        frozen = json.loads(mpath.read_text())["sha256"]
        drift = {k: (frozen.get(k), v) for k, v in manifest["sha256"].items() if frozen.get(k) != v}
        if drift:
            print(json.dumps({"drift": drift}, indent=1))
            raise SystemExit(f"Regenerated prompts do not match the frozen {mpath.name}; check the Forma commit. "
                             "Use --force only to start a new, separate frozen run.")
        print(f"Prompts regenerated and match the frozen {mpath.name}.")
        return
    mpath.write_text(json.dumps(manifest, indent=1))
    print(json.dumps({k: manifest[k] for k in ("sha256", "spec_chars", "spec_contains_full_canonical_script")}, indent=1))


if __name__ == "__main__":
    main()
