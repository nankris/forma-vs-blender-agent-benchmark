# Harness findings

Three things found while building and validating the mesh checker. They matter for anyone who tries to reproduce the Forma authors' published pass rates.

## 1. Forma GLB export is Y-up at the pinned commit; the authors' verifier expects Z-up

Forma commit `8166c1d` switched GLB export to glTF Y-up (stamped as `asset.extras.forma_yup=true`). The authors' `bench/verify.py` compares against Z-up references with no axis handling, so at the pinned commit (`bbd1023`) it fails 0 of 6 canonical Forma outputs (bounding-box error 0.47 to 1.4, IoU 0.04 to 0.61). Their published pass rates predate that commit.

Our loader (`scripts/verify.py`) rotates Forma GLBs to Z-up when the `forma_yup=true` stamp is present. Thresholds are unchanged. This is Amendment 2, item 1 in `docs/preregistration.md`.

## 2. The authors' Chamfer metric is not deterministic

In trimesh 5.2.2, `np.random.seed` does not seed `trimesh.sample.sample_surface`, so the authors' "seed 42" has no effect. Chamfer varied by about 2.7% run to run on one mesh (0.1392 to 0.1430). Our verifier passes the seed explicitly (42 for the candidate mesh, 43 for the reference; using the same seed for both makes identical meshes score exactly 0 and biases the metric low). Amendment 2, item 2.

## 3. A mesh with one flipped face passes both verifiers

Watertightness is checked by edge counts, so a single flipped face is not caught by our verifier or the authors'. This is a limitation of both. Amendment 2, item 4.

## Validation

Our verifier and the authors' agree on all 48 validation cases under the registered tolerances, and 30 of the 36 deliberately broken meshes are rejected; the 6 that pass are the single-flipped-face cases from finding 3 (`results/verifier_validation.json`, `results/verifier_validation_ext.json`).
