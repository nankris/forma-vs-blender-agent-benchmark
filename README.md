# Forma vs headless Blender: an agent benchmark

A pre-registered, independent test of six public claims made for [Forma](https://github.com/wrong-nebula/forma), a small Rust 3D engine for AI agents, against headless Blender (`bpy`).

**Write-up:** *Forma vs Headless Blender: 80x Faster, 7.7x Fewer Tokens, but No Better at Getting the Model Right* (not yet published). It will appear on [Tech in General](https://nandigamharikrishna.substack.com).

**Status:** finished. Every number below comes from `results/summary.json` (tier 1) and `results/summary_tier2.json` (tier 2). `scripts/analyze.py` writes both files from the raw JSONL, and re-running it on the committed raw data reproduces them exactly.

> **Low Power Mode note.** All engine timings in this repo (E1 speed, E2 memory, and every millisecond figure) were measured on an Apple M2 MacBook with **macOS Low Power Mode switched on**. The pre-registration asked for a primary run on AC power with Low Power Mode off. That was not possible in the session (no `sudo`), so **no engine run meets the registered primary conditions**. Absolute milliseconds will be different with Low Power Mode off. The Forma/Blender ratio on the six core tasks stayed at 80x to 81x across all three recorded runs (battery, AC, battery), but behaviour with the mode off was not tested. Each run's power state is in its `results/engine/<label>/meta.json`.

## Question

Forma's README claims that, against headless Blender, it is:

- **E1** about 77x faster (cold-start evaluate and GLB export),
- **E2** about 16x lighter on peak memory,
- **E3** about 530x smaller to install,

and that models using it write:

- **A1** 3.49x fewer completion tokens,
- **A2** pass by turn 3 more often (+16.4 points),
- **A3** pass at turn 1 more often (+12.0 points).

Do these hold on another machine, under a plan written down before the runs?

## Setup

- **Engines:** Forma 0.4.2 at commit `bbd1023`, native binary built with cargo (not the WASM build); Blender 5.0.1 run as `Blender --background --factory-startup`. Apple M2, macOS 15.4.1.
- **Tasks:** from the Forma authors' own `bench/tasks.py`. Tier 1 (pre-registered primary): 6 tasks (`flange_plate`, `pipe_tee`, `beveled_enclosure`, `hex_nut`, `subdiv_mug`, `pedestal_bowl`), 3 reps, 72 agent episodes. Tier 2 (Amendment 3, written after tier 1 was analysed): all 12 tasks in the authors' suite, 5 reps, 240 episodes. The tiers are reported separately and never merged.
- **Engine protocol:** per task and backend, 3 discarded warm-ups then 20 timed fresh-process runs, order shuffled each rep; wall time includes process spawn. Peak RSS measured in a separate pass with `/usr/bin/time -l`.
- **Agent protocol:** Claude Haiku (`claude-haiku-5-5`, Claude CLI, tools disabled) and Gemini Neon (`gemini-4-neon-high`, `agy -p`). Each episode gets up to 3 turns; output is checked by our own mesh verifier (watertight, non-manifold edges, bounding box, Chamfer, volumetric IoU, normal agreement against a reference mesh).
- **Tokens (A1):** method M1, the registered primary, counts the visible reply text with tiktoken `o200k`. Method M2 uses provider-reported output tokens (includes hidden reasoning).
- **Verdict rule:** "holds" if our point estimate is at least half the claim (for A2/A3: Forma minus bpy at least half the claimed gap). Task-clustered bootstrap, 10,000 resamples, seed 0. No multiplicity correction; verdicts are descriptive.

Full plan and amendments: [`docs/preregistration.md`](docs/preregistration.md).

## Results

| Claim | Claimed | Tier 1 (6 tasks) | Tier 1 95% CI | Tier 2 (12 tasks) | Tier 2 95% CI | Verdict (both tiers) |
|---|---|---|---|---|---|---|
| E1 speed | 77x | 80.7x | 31.9 to 124.2 | 108.5x | 74.6 to 125.4 | holds (Low Power Mode on) |
| E2 peak memory | 16x | 63.8x | 45.1 to 74.3 | 70.3x | 61.3 to 74.6 | holds (Low Power Mode on) |
| E3 install size | 530x | 426x | n/a | 426x | n/a | holds |
| A1 tokens (M1) | 3.49x | 7.81x | 6.21 to 10.04 | 7.72x | 6.70 to 8.94 | holds |
| A2 pass by turn 3 | +16.4 pts | -2.8 pts | -8.3 to 0.0 | -1.7 pts | -4.2 to 0.0 | fails, inconclusive |
| A3 pass at turn 1 | +12.0 pts | -5.6 pts | -27.8 to 16.7 | -3.3 pts | -15.0 to 7.5 | fails, inconclusive |

"Fails, inconclusive" means the point estimate is at or below zero and the confidence interval includes zero. We did **not** find Forma worse at getting the model right; we found no evidence it is better, on these two models and these tasks.

Highlights (tier 2 unless stated; details in [`docs/results-notes.md`](docs/results-notes.md)):

- **Engine (Low Power Mode on):** Forma runs a task in about 5 to 45 ms, Blender in about 840 to 870 ms. Per-task E1 ranges from 19x (`subdiv_mug`) to 146x (`arched_bridge`). Forma peak RSS 2.5 to 5.1 MiB vs Blender 209.6 to 213.4 MiB. Forma binary 2.04 MB vs Blender app 868.7 MB on disk. All 24 engine outputs passed the mesh verifier.
- **Tokens:** bpy replies were 7.72x longer than Forma replies (Haiku 6.9x, Neon 8.3x). With provider-reported tokens including reasoning (M2) the pooled ratio is 2.27x, still above the 1.745x threshold. Say which method when quoting.
- **Pass rates:** Forma passed by turn 3 in 118 of 120 episodes, bpy in 120 of 120. At turn 1: Forma 103 of 120 (85.8%), bpy 107 of 120 (89.2%).

Charts: `results/chart_engine_tier2.png`, `results/chart_tokens_tier2.png`, `results/chart_pass_rates_tier2.png` (tier 1 versions without the `_tier2` suffix).

## Harness findings

Building the checker turned up three issues that matter for reproducing the authors' numbers: Forma's GLB export became Y-up at a commit after their published results, while their verifier expects Z-up; their Chamfer seed has no effect in trimesh 5.2.2; and a mesh with one flipped face passes both verifiers. See [`docs/harness-findings.md`](docs/harness-findings.md).

## Caveats

- **Low Power Mode on for every engine run** (see the note at the top). No primary engine run exists.
- **Neon tool use.** `agy` has no switch to disable tools. 26 of 120 Neon episodes (21 bpy, 5 Forma) showed tool activity, including running Blender commands in some bpy episodes, which gave those episodes a self-test channel. All 10 of Neon's turn-1 failures are among these flagged episodes. They stay in the primary analysis; without them Neon's A3 gap is 0.0 points (n = 94).
- **Model settings differ from the authors'.** They used low reasoning effort at temperature 0. The CLIs used here expose neither; Neon is the high-reasoning variant and Haiku runs at default settings (with extended thinking).
- **Two models only**, 3 or 5 reps per task and backend. Other models may behave differently.
- **Tier 2 was added after tier 1 was analysed.** Its six extra tasks are exactly the rest of the authors' suite; no thresholds or rules changed. Tier 1 and tier 2 agree on every verdict.
- **Environment differs from the authors'** (Blender 5.0.1 vs 5.3; macOS vs Linux). The task prompts are the authors' own, and the system prompt still says "Blender 5.3".
- Engine runs use `forma eval --strict`; agent episodes do not, matching the authors' agent harness. E1 compares whole toolchains, and the two engines' meshes are not identical.
- Results apply to Forma commit `bbd1023`; Forma is moving quickly.

## Repository layout

```
scripts/
  setup.sh             fetch Forma at the pinned commit into vendor-ref/ (git-ignored) and build it
  freeze_prompts.py    regenerate system and task prompts from vendor-ref and check them against configs/manifest*.json
  validate_verifier.py build reference meshes with Blender and validate our verifier against the authors'
  engine_bench.py      engine speed / memory / size runs  -> results/engine/<label>/
  agent_bench.py       agent episodes                     -> results/agent/episodes.jsonl
  analyze.py           summaries and charts from the raw JSONL
  verify.py, common.py mesh verifier and shared paths
configs/manifest.json, manifest_ext.json   SHA-256 of the frozen prompts
results/               raw JSONL, summaries, charts, verifier validation
docs/                  pre-registration, results notes, harness findings
```

## Prompt configs: why they are not in the repo

The system and task prompts are derived from Forma's GPL-3 source (the task text in `bench/tasks.py`, the authors' bpy system prompt, and the output of `forma spec`). To keep GPL text out of this MIT repo, the prompt files (`configs/system_*.txt`, `configs/task_prompts*.json`) and the Blender reference meshes (`configs/ref/`) are **git-ignored and regenerated locally**. What is committed is `configs/manifest.json` and `configs/manifest_ext.json`: the SHA-256 of every frozen prompt, plus a check that `forma spec` contains no full canonical solution script for any task.

`scripts/freeze_prompts.py` rebuilds the prompts from the pinned Forma checkout and stops with an error if any hash differs from the manifest. `scripts/agent_bench.py` checks the same hashes again before any episode runs. So a reproduction uses exactly the prompts the results were produced with, without this repo redistributing them.

The recorded model replies in `results/agent/episodes.jsonl` are kept. They are model outputs (scripts in Forma-Pipe or bpy), not copies of Forma source; a check found no full canonical script in the `forma spec` text given to the models. Local home-directory paths in three Neon tool-use logs were replaced with `/Users/<user>/...`.

## Reproduce

Requirements: macOS or Linux, Python 3.12, Rust (cargo), Blender 5.x, and for the agent part the `claude` and `agy` CLIs with their own accounts.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

scripts/setup.sh                                   # Forma at bbd1023 -> vendor-ref/ (not committed)
export BLENDER_BIN=/path/to/blender                # default is the macOS app path
python scripts/freeze_prompts.py                   # core 6 prompts, checked against configs/manifest.json
python scripts/freeze_prompts.py --ext             # extra 6 prompts, checked against configs/manifest_ext.json
python scripts/validate_verifier.py                # reference meshes + verifier validation (core 6)
python scripts/validate_verifier.py --tasks ext6   # extra 6

python scripts/engine_bench.py --label my_run --tasks all12
python scripts/agent_bench.py --out results/agent_new --tasks all12 --reps 5

# Re-create the published summaries from the committed raw data (needs only numpy, scipy, matplotlib):
python scripts/analyze.py --tier 1 --engine-label ac_lpm_on
python scripts/analyze.py --tier 2 --engine-label battery_lpm_all12
```

`engine_bench.py` measures peak RSS with `/usr/bin/time -l` (the macOS form); on Linux, adapt that call to `/usr/bin/time -v`.

## Licences

- **Code in this repository:** MIT (see `LICENSE`).
- **Forma** is GPL-3.0. It is **referenced, not vendored**: no Forma source, prompts derived from it, or reference scripts are committed here. `scripts/setup.sh` clones it at the pinned commit into `vendor-ref/`, which is git-ignored, for local use only.
- **Blender** is GPL and is used only as an installed external program.
- Model replies in `results/agent/episodes.jsonl` were produced by Claude Haiku and Gemini Neon for this benchmark.

No affiliation with the Forma authors or the Blender Foundation.
