# Pre-registration (written before any run)

Date: 3 Dec 2026. Forma pinned at commit `bbd102391bb58932fdbcc3a5865486ccb5245487`. Blender: the installed 5.0.1 (the Forma authors used 5.3; this difference is a stated limitation).

## Claims under test (copied from Forma's README)
Engine: E1 ~77x faster cold-start eval + GLB export; E2 peak RSS 6-14 MB vs 223 MB; E3 binary ~1.7 MB vs 953 MB install.
Agent: A1 3.49x fewer completion tokens on average (max 15.5x); A2 Pass@3 95.5% vs 79.1%; A3 Pass@1 67.2% vs 55.2%.

## Engine protocol
- Native `forma` release binary built by cargo; no npx/WASM.
- Tasks: the 6 core tasks, using each task's reference Forma-Pipe script and its reference `bpy` script from Forma's `bench/tasks.py`.
- Per task and backend: 3 warm-up discards, then 20 timed cold-process runs. Wall time via monotonic clock around the full process (start to GLB written). Peak RSS via `/usr/bin/time -l`. Report median and IQR.
- Blender run as `Blender --background --factory-startup --python script.py`.
- Size: binary bytes vs `/Applications/Blender.app` bytes (`du -sk`).
- Quality: watertight, non-manifold edge count, bbox vs spec, and Chamfer / volumetric IoU vs reference mesh if `trimesh` + `scipy` install in a venv.
- Verdict rule: a claim "holds" if our median ratio is within 50% of the stated number in the claimed direction (e.g. E1 holds if >= 38x); "directionally holds" if > 1x but outside that; "fails" otherwise. Mac numbers may differ from the authors' Linux numbers; report anyway.

## Agent protocol
- Models: Claude Haiku (via the Claude CLI), Gemini Neon `gemini-4-neon-high` (via `agy -p`, AI credits off). Fallback order if limited: Claude, Antigravity, Codex, Nemotron. Record which model actually answered every run; a fallback-served run is flagged, not silently merged.
- 6 tasks x 2 backends x 3 attempts x 2 models = 72 runs. Forma backend gets `forma spec` (~355 tokens) as reference; bpy backend gets the equivalent short system prompt. Same task prompt text for both. Prompts frozen in `configs/` before the first run.
- Attempts are independent samples (fresh context, temperature default), not retries with feedback. Pass@1 = mean over attempts; Pass@3 = at least one of 3 passes.
- Pass = script executes, single watertight manifold mesh, bbox within the task tolerance, and IoU/Chamfer thresholds from `bench/verify.py` semantics (re-implemented here, not copied).
- Tokens: completion tokens from API usage where available, otherwise o200k tiktoken count of the output; the method is recorded per run. Ratio = bpy / Forma completion tokens, per model, mean and max, only on tasks where both backends passed AND on all tasks (report both).
- With n=72 the intervals are wide; report Wilson 95% CIs for pass rates and bootstrap CIs for ratios. No claim of significance on differences smaller than the CI.

## Pre-declared limitations
Two models, not 12; 6 tasks; 3 attempts; Blender 5.0.1 vs 5.3; macOS vs Linux; the task prompts are the authors' own, which may favour Forma.

## Stopping rules
If the native build or the Forma CLI cannot run on macOS after one fix attempt, stop and report that as the result. If an agent model is rate-limited, wait or follow the fallback order; do not drop runs. Cost: no paid API spend beyond the existing subscriptions; no Colab/Kaggle/GPU; no Docker.

---

# Amendment 1 (3 Dec 2026, before any run; answers Gate 1 round 1 blockers B1 to B7)

No benchmark run of any kind has happened yet. Only `rustup` and a clone of Forma at the pinned commit exist. Where this amendment conflicts with the text above, this amendment wins. Round 1 review: `docs/review/gate1_opus_round1.md`.

## B1. Episode definition (replaces the Pass@1 / Pass@3 text above)
- An **episode** is the authors' protocol: up to 3 turns (`eval_matrix.py` `run_trial`, `max_turns=3`). After a failed turn the model gets the authors' feedback message, re-implemented with the same wording: bpy exec failure `Blender error or missing GLB:\n<last 900 chars of diagnostics>\nFix and output ONLY the corrected ```python``` block.`; bpy verify failure `Mesh failed checks (<fail reasons>): watertight=.., NM=.., bbox=(..), vol=... Fix and output ONLY the corrected ```python``` block.`; pipe exec failure `Forma error (rolled back):\n<diag>\nFix and output ONLY the corrected ```pipe``` block.`; pipe verify failure `Forma state:\n<diag>\nFailed target check: <fail reasons>. Fix and output ONLY the corrected ```pipe``` block.`
- Each of the 72 episodes (2 models x 6 tasks x 2 backends x 3 repeats) starts from a fresh context and is independent of the others.
- **A3 primary** = share of episodes that pass on turn 1 (authors' `pass_at_1`). **A2 primary** = share of episodes that pass by turn 3 (authors' `passed`).
- **Secondary, exploratory**: for each cell (model x task x backend), the share of cells where at least one of the 3 repeats passes on turn 1. This is the prereg's original "Pass@3" reading; it is not the authors' quantity and is not used for verdicts.
- Code extraction: the authors' regexes (`extract_python` for bpy, `extract_code` for pipe). A reply without a fenced block is treated as code as-is (authors' behaviour). Empty reply or CLI error: the turn counts as a failed turn with feedback `Empty or missing reply. Output ONLY the corrected code block.`; a CLI-level failure that returns no model output at all is retried once, then recorded as `infra_fail` and re-queued (never counted as a model failure).
- Timeouts: bpy script 30 s, Forma 15 s (authors' values).

## B2. Token metric (replaces the A1 text above)
- **A1 primary** = (sum of bpy completion tokens) / (sum of Forma completion tokens), per model and pooled over the two models, over all turns of all episodes, passing or failing. This is the authors' estimator (ratio of sums).
- Method **M1**: `tiktoken` o200k count of the full visible reply text of every turn, both backends. Always computed, used for the primary verdict because it is available for every run and model.
- Method **M2**: provider-reported completion tokens (including reasoning where reported). Reported only for a model whose CLI returns usage for every run; used as a robustness check. A ratio never mixes M1 and M2.
- Per-task ratios, mean of per-task ratios, the "both passed" subset and the max ratio are reported descriptively. The authors' "max 15.5x" is a maximum over 12 cells and is not tested.
- If one backend has zero tokens for a cell the ratio is undefined and that cell is reported as such; sums are unaffected.
- CLI wrappers (Claude Code, `agy`) add their own system prompts; M2 would include that overhead, which is one more reason M1 is primary.

## B3. Verdict rules (replaces the "within 50%" rule)
Claimed values and thresholds, fixed now:

| Claim | Claimed | Holds if | Directionally holds if | Fails if |
|---|---|---|---|---|
| E1 speed ratio (Blender / Forma, median of per-task median wall time, each ratio computed per task then median) | 77x | >= 38.5x | > 1x and < 38.5x | <= 1x |
| E2 RSS ratio (Blender / Forma peak RSS) | 16x to 36x (6 to 14 MB vs 223 MB); lower bound 16x used | >= 8x | > 1x and < 8x | <= 1x |
| E3 size ratio (Blender.app / forma binary) | about 530x (953 MB vs about 1.7 MB) | >= 265x | > 1x and < 265x | <= 1x |
| A1 token ratio (sum bpy / sum Forma, M1) | 3.49x | >= 1.745x | > 1x and < 1.745x | <= 1x |
| A2 (episode pass by turn 3), Forma minus bpy, pp | 95.5 - 79.1 = 16.4 pp | gap >= 8.2 pp and Forma > bpy | 0 < gap < 8.2 pp | gap <= 0 |
| A3 (turn-1 pass), Forma minus bpy, pp | 67.2 - 55.2 = 12.0 pp | gap >= 6.0 pp and Forma > bpy | 0 < gap < 6.0 pp | gap <= 0 |

A result larger than the claim also counts as "holds". Each verdict also carries the flag **inconclusive** when the 95% CI of the ratio or difference includes the null (1x or 0 pp). The CI is a task-clustered bootstrap (resample tasks with replacement, 10,000 resamples, seed 0). For engine ratios the clusters are the 6 tasks. For agent claims the clusters are the 6 tasks (models pooled) and the per-model results are also reported. Pass rates additionally get Wilson intervals for display only. With 12 independent cells per backend this is descriptive, not a significance test; six claims are reported without multiplicity correction and say so.

## B4. Agent isolation and settings
- Every model call runs in a fresh empty temporary directory outside the repo, with no `vendor-ref/` reachable by relative path. Claude is called with all tools disabled (`--tools ""`), a custom system prompt, no session persistence beyond the episode, and JSON output. `agy` has no tool-disable switch; it runs in the empty temp directory, in plan mode, with its output format `stream-json` so tool calls can be detected. Any `agy` run that shows a tool call or a file read is flagged and reported in a sensitivity analysis; the primary analysis keeps all of them but the appendix shows the result with them removed.
- System prompts: bpy backend uses the authors' `SYSTEM_PROMPT_BPY` verbatim ("Blender 5.3" left unchanged; we run 5.0.1). Forma backend uses the authors' `get_system_prompt("pipe")` construction verbatim, with the output of `forma spec --dialect pipe` from the binary we built. Task prompt text is the authors' `TaskSpec.prompt`, identical for both backends. Frozen into `configs/` with a SHA-256 before the first run.
- Before the first run, `forma spec --dialect pipe` is diffed against the 6 canonical scripts and against the 6 task prompts, and any overlap (worked examples that solve a task) is reported in the write-up as a threat to validity.
- Sampling: the authors used temperature 0.0 and reasoning effort `low`. The Claude and `agy` CLIs do not expose temperature. Settings are recorded per run. `gemini-4-neon-high` is labelled a **high-reasoning deviation** from the authors' `low` (the authors themselves report bpy token use rising at high reasoning). Claude Haiku is run at default settings and labelled as such.

## B5. Fallback handling
- Pinned model IDs: Claude Haiku (alias `haiku`, served ID read from the CLI's JSON output and logged per run) and `gemini-4-neon-high`. The served model ID is logged per run.
- The primary analysis uses only runs served by the designated model. Fallback-served runs (Claude, Antigravity, Codex, Nemotron order) go to a separate appendix and are never merged into a designated model's cell. If a cell cannot be completed by its designated model within 72 h of the first agent run, that model's results are reported as incomplete. Runs are never substituted silently.

## B6. Pass criteria and verifier validation (replaces the Pass line above)
- Pass = file loads; no NaN vertices; watertight and 0 non-manifold edges; `bbox_err <= max(0.08, 0.03 * diag_ref)` measured against the task's `expected_bbox`; symmetric Chamfer (mean of the two directional means, 4096 surface samples per mesh, `np.random.seed(42)`) `<= 0.025 * diag_ref`; volumetric IoU `>= 0.80` from the generalized winding number on a 24 cubed grid (14 cubed if either mesh has > 25,000 faces), 2% padding; mean absolute normal agreement `>= 0.85`. Meshes are loaded as trimesh loads them, scenes concatenated, vertices merged, no axis rotation. This mirrors the authors' semantics but is our own implementation.
- `components == 1` (single mesh) is reported as a **secondary, stricter** criterion; the authors' verifier does not enforce it, so a primary pass does not require it.
- Reference meshes are regenerated with Blender 5.0.1 from the authors' `ref_bpy` scripts into `configs/ref/` and the authors' shipped references are compared against them (reported).
- **Validation gate before any agent run**: (a) our verifier passes each regenerated reference against itself, 6/6; (b) our verifier passes Forma's output for each canonical Forma-Pipe script, 6/6; (c) our verifier and the authors' `verify.py` (run in the venv, not copied into our repo) agree on the pass/fail result and on bbox_err, Chamfer and IoU to within 5% relative on (a), (b) and at least 6 deliberately broken meshes (a hole, scaled 1.2x, shifted, a duplicate shell, a flipped face, a missing cap). If any check disagrees, stop and report; do not tune thresholds.

## B7. Engine protocol details
- Forma command: `forma eval --strict --out out.glb` with the script on stdin (authors' `gate_verify.py`). Blender command: `Blender --background --factory-startup --python s.py`, where `s.py` = `OUT_PATH = ...` + `HEADER_BPY` + task `ref_bpy` + `EXPORT_FOOTER`, as in the authors' harness (including the in-script `read_factory_settings(use_empty=True)`). No other Blender flags in timed runs.
- Timing: `time.perf_counter()` around `subprocess.run` (includes process spawn, as the authors did). "Cold" here means a fresh process with a warm file cache after 3 discarded runs per task and backend; it is not a purged-cache cold start and is named "fresh-process" in the write-up.
- Run order: backend and task order randomised and interleaved per repetition (seed 0) to spread thermal drift. Machine on AC power, Low Power Mode off, other apps closed; power state and `pmset -g therm` output logged before and after.
- RSS: `/usr/bin/time -l` "maximum resident set size" (bytes on macOS) converted to MiB; "peak memory footprint" from the same output also recorded. E2 is measured on an empty `pass` script for Blender (the authors' 223 MB basis) and separately on each task workload. The process tree is checked once for child processes.
- Size (E3): `du -sk` of `/Applications/Blender.app` and the forma release binary's byte size; the build profile is the repo's `Cargo.toml` release profile (recorded), binary not further stripped.
- Failed engine runs are excluded from timing statistics and counted and listed.
- Meshes are not identical across backends (Forma's pipe scripts use different segment counts and primitives than the bpy references, and the two GLB writers differ). E1 compares whole toolchains; this is stated in the write-up.

## Reproducibility log items (added)
Record at run time: Forma commit, `rustc` and `cargo --version`, Blender build hash, macOS version, `claude` and `agy` CLI versions, Python package versions (`uv pip freeze`), power/thermal state.

## Amendment 1b (3 Dec 2026, before any run; answers Gate 1 round 2 remaining blockers B4 and B7 and the three notes)

- **B4 agy isolation.** `agy` has no tool-disable switch and could in principle read absolute paths. Mitigations, all pre-declared: (1) `agy` runs with `--sandbox --mode plan` in a fresh empty temp directory outside the repo; (2) its `stream-json` output is parsed for any tool call, file read or shell command, and any such run is flagged `tool_use=true`; (3) the primary analysis keeps flagged runs (dropping them would be a post-hoc choice) and a sensitivity analysis reports every `agy` claim with flagged runs removed; (4) the write-up states that isolation for `agy` is detected, not enforced. For Claude, `--tools ""` removes tool access (enforced).
- **B4 sampling limitation.** Neither CLI lets us set temperature or reasoning effort. The authors ran temperature 0.0 and reasoning effort `low`. Our agent numbers are therefore not directly comparable to theirs and the write-up must say so; they test whether the qualitative claims (fewer tokens, higher pass rate for Forma) hold under our settings, not whether the authors' exact numbers replicate.
- **B7 agent-episode Forma command.** Agent episodes use the authors' harness command `forma eval --dialect pipe --out <glb>` with the code on stdin, **without** `--strict` (as `run_forma("pipe", ...)` in `eval_ablation.py`). The engine benchmark uses `--strict` as in `gate_verify.py`. Both are as the authors did and the difference is stated in the write-up.
- **B7 engine repetitions restated.** Per task and backend: 3 discarded warm-up runs, then 20 timed runs (unchanged from the original text).
- **Declared deviation.** The empty-reply feedback message in B1 is ours, not the authors'; it only fires on an empty reply and is counted per run.
- **bbox basis.** As in the authors' `eval_matrix.py`, `bbox_err` is measured against the task's `expected_bbox` (spec values), while `diag_ref` and Chamfer/IoU use the reference mesh. The B6(c) cross-check calls the authors' `verify_mesh` with `expected_bbox=task.expected_bbox` so both sides compare like with like.
- **Stale text.** Where the original text above says "within 50% of the stated number" or "Wilson 95% CIs ... bootstrap CIs", Amendment 1 B3 replaces it (task-clustered bootstrap for verdicts, Wilson for display only).

## Amendment 2 (3 Dec 2026, before any engine or agent run; found while executing the B6 validation gate)

No timed engine run and no agent episode has happened yet. Four verifier-harness findings, all disclosed, none changes a pass threshold:

1. **Forma GLBs are Y-up at the pinned commit; the authors' verifier expects Z-up.** Forma commit `8166c1d` (3 Dec 2026) switched `.glb` export to glTF Y-up and stamps `asset.extras.forma_yup=true`. The authors' references and their bpy exports are Z-up (`export_yup=False`) and `bench/verify.py` does no axis handling, so their own verifier fails 6/6 canonical Forma outputs at this commit (measured: bbox_err 0.47 to 1.4, IoU 0.04 to 0.61). Their reported results predate that commit. Fix, applied identically to every Forma file: our loader rotates a GLB to Z-up (`(a,b,c) -> (a,-c,b)`) only when it carries the `forma_yup=true` stamp. bpy GLBs are never rotated. This is a representation fix, not a threshold change. The write-up reports the finding.
2. **`np.random.seed` does not seed `trimesh.sample.sample_surface` in trimesh 5.2.2.** The authors' "seed 42" is therefore ineffective and their Chamfer varies run to run (measured 0.1392 to 0.1430 on one mesh, about 2.7% spread). Ours passes `seed=` explicitly, 42 for the candidate and 43 for the reference (the same seed for both makes identical meshes score Chamfer 0 and biases the metric low).
3. **Cross-check tolerance (refines B6(c)).** Pass/fail must agree exactly; `bbox_err` and `iou` within 5% relative; Chamfer within 10% relative because the authors' sampler is unseeded. Rationale: the measured run-to-run spread of the authors' own Chamfer exceeds the 5% first written. This is a validation-gate tolerance on a sampling-noise metric, not a pass criterion for any run.
4. **Informational case.** A mesh with one flipped face passes both verifiers (watertightness is edge-count based, not winding based). It is kept in the validation set as informational and is not a rejection test. Reported as a limitation of both verifiers.

**Validation gate result** (`results/verifier_validation.json`, produced by `scripts/validate_verifier.py`): regenerated references verify against themselves 6/6; Forma canonical outputs (after the Y-up fix) 6/6; 30 of 30 non-informational broken meshes rejected; our verifier and the authors' agree on all 48 cases under the tolerances above; the authors' verifier on the raw Y-up Forma GLBs passes 0/6 (evidence for finding 1). Regenerated references (Blender 5.0.1) versus the authors' shipped references: see `shipped_vs_regenerated_ref` in the same file.

## Amendment 3 (3 Dec 2026 about 20:00 IST; tier 1 data are already collected and analysed; written before any extension run)

**Reason.** Hari asked for a more thorough test. The authors' suite has 12 tasks and the original design used 6. This amendment adds an extension tier. It changes nothing about tier 1.

**Honest ordering.** Tier 1 (6 tasks, 3 reps, 72 episodes, plus the engine prelim) was run and summarised before this amendment, so the extension is not blind to tier 1 results. To limit researcher freedom: the extension tasks are exactly the six remaining tasks of the authors' suite (`l_bracket`, `slotted_block`, `stepped_shaft`, `table_frame`, `arched_bridge`, `chess_pawn`), no task is chosen or dropped by us, and every threshold, verdict rule (B3), pass criterion (B6), token metric (B2) and prompt template is unchanged.

**Tiers.**
- **Tier 1 (primary, as pre-registered):** 6 core tasks, reps 1 to 3, 72 episodes. Its numbers stay in `results/summary.json` and `results/summary.md` and are not recomputed or replaced.
- **Tier 2 (extension, reported separately):** all 12 tasks, reps 1 to 5, Haiku and Neon, both backends = 240 episodes. 72 already exist (tier 1). New episodes: 6 extension tasks x 5 reps x 2 backends = 60 per model, plus reps 4 and 5 of the 6 core tasks = 24 per model, so 84 per model, 168 total. Reported with the same claims table (`results/summary_tier2.*`), pooled and per model. Tier 2 is never merged into tier 1.
- Sonnet is **not** added as a third model (Claude quota is shared with the other experiments; stated as a limitation).

**Engine extension.** One engine run over all 12 tasks (3 warm-ups discarded, 20 timed runs per task and backend, 5 RSS runs, same protocol and shuffling seed). Tier 1 engine claims are computed on its 6 core tasks, tier 2 on all 12, from the same runs. The primary run needs AC power and Low Power Mode off (unchanged). Every engine run is labelled with its power state in `meta.json`. Runs done with Low Power Mode on are reported with that label and never presented as primary. Already collected and kept as labelled secondary data: `battery_lpm_prelim` (battery, LPM on, 6 tasks) and `ac_lpm_on` (AC, LPM on, 6 tasks).

**Gates before any extension agent episode (same as tier 1).**
1. Verifier validation on the six extension tasks via `scripts/validate_verifier.py --tasks ext6 --out verifier_validation_ext.json`: references regenerate and verify against themselves, canonical Forma outputs pass (after the Y-up fix), broken meshes are rejected, our verifier and the authors' agree under the Amendment 2 tolerances. If a task fails the gate for a verifier reason it is reported as a harness finding and the tier 2 table is shown with and without it; no threshold is changed.
2. Extension task prompts are frozen with SHA-256 in `configs/manifest_ext.json` (`scripts/freeze_prompts.py --ext`). The system prompts are asserted byte-identical to the frozen tier 1 ones. `forma spec` leakage (whether the spec text contains a full canonical script) is reported for the extension tasks as it was for tier 1.
3. A Sonnet narrow check of the amendment against the diff before launch.

**Pacing and stop rules.** Neon episodes run one at a time in the background, resumable, with `/usage` checks between waves; stop and report if the five-hour or weekly remaining fraction is low. AI credits stay off. A fallback-served episode is flagged and kept out of the primary table as in B5. Disk free must stay above 3 GB.

**Pre-declared reading of tier 2.** It reports the same six claims on a larger, fixed task set and tests whether the tier 1 direction survives. If tier 1 and tier 2 disagree on a verdict, both are stated and tier 1 is not rewritten. With 12 tasks the task-clustered bootstrap is still the verdict basis; Wilson intervals remain display only.
