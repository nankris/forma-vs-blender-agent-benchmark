"""Independent mesh verifier (our own implementation, pre-registered in Amendment 1 B6).

Pass = loads; no NaN vertices; watertight and 0 non-manifold edges; bbox_err <= max(0.08, 0.03*diag_ref)
against the task's expected_bbox; symmetric Chamfer (4096 surface samples, seed 42) <= 0.025*diag_ref;
volumetric IoU >= 0.80 (generalized winding number, 24^3 grid, 14^3 if either mesh > 25k faces, 2% padding);
normal agreement >= 0.85. components == 1 is reported as a secondary stricter flag.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

N_SAMPLES = 4096
SEED = 42


# Y-up (glTF convention) -> Z-up: (a, b, c) -> (a, -c, b). Applied only to GLBs that Forma stamped
# asset.extras.forma_yup=true (Forma commit 8166c1d switched its GLB export to Y-up after the authors'
# benchmark was run; their verifier was not updated). bpy GLBs are exported Z-up (export_yup=False), unstamped.
_YUP_TO_ZUP = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])


def forma_yup_stamp(path: Path) -> bool:
    """True if a GLB carries asset.extras.forma_yup == true in its JSON chunk."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(20)
            if len(head) < 20 or head[:4] != b"glTF":
                return False
            jlen = struct.unpack("<I", head[12:16])[0]
            doc = json.loads(fh.read(jlen))
        return bool(doc.get("asset", {}).get("extras", {}).get("forma_yup") is True)
    except Exception:
        return False


def load_mesh(path: Path) -> trimesh.Trimesh:
    """Load as trimesh does (scenes concatenated, duplicate vertices merged). The only axis change is the
    Forma-stamped Y-up -> Z-up normalisation above (Amendment 2); other files are not rotated."""
    mesh = _load_raw(path)
    if forma_yup_stamp(Path(path)):
        mesh.vertices = np.asarray(mesh.vertices) @ _YUP_TO_ZUP.T
    return mesh


def _load_raw(path: Path) -> trimesh.Trimesh:
    obj = trimesh.load(str(path), force=None)
    if isinstance(obj, trimesh.Scene):
        parts = [g for g in obj.dump() if isinstance(g, trimesh.Trimesh) and len(g.faces) > 0]
        if not parts:
            raise ValueError("no mesh geometry in file")
        mesh = trimesh.util.concatenate(parts)
    elif isinstance(obj, trimesh.Trimesh):
        mesh = obj
    else:
        raise ValueError(f"unsupported content: {type(obj).__name__}")
    if len(mesh.faces) == 0:
        raise ValueError("mesh has no faces")
    mesh.merge_vertices(merge_tex=True, merge_norm=True)
    return mesh


def nonmanifold_edge_count(mesh: trimesh.Trimesh) -> int:
    """Edges not shared by exactly two faces."""
    e = np.sort(mesh.edges, axis=1)
    if len(e) == 0:
        return 0
    _, counts = np.unique(e, axis=0, return_counts=True)
    return int(np.count_nonzero(counts != 2))


def winding_inside(mesh: trimesh.Trimesh, pts: np.ndarray) -> np.ndarray:
    """Generalized winding number > 0.5 (Van Oosterom-Strackee solid angle per triangle), chunked."""
    tri = mesh.triangles.astype(np.float64)
    lo, hi = mesh.bounds[0] - 1e-6, mesh.bounds[1] + 1e-6
    cand = np.nonzero(np.all((pts >= lo) & (pts <= hi), axis=1))[0]
    out = np.zeros(len(pts), dtype=bool)
    if len(cand) == 0:
        return out
    chunk = max(1, min(256, 200_000 // len(tri)))
    for s in range(0, len(cand), chunk):
        idx = cand[s : s + chunk]
        p = pts[idx][:, None, :]
        a, b, c = tri[None, :, 0, :] - p, tri[None, :, 1, :] - p, tri[None, :, 2, :] - p
        la, lb, lc = (np.linalg.norm(v, axis=2) for v in (a, b, c))
        num = np.einsum("pfi,pfi->pf", a, np.cross(b, c))
        den = (la * lb * lc + np.einsum("pfi,pfi->pf", a, b) * lc
               + np.einsum("pfi,pfi->pf", b, c) * la + np.einsum("pfi,pfi->pf", c, a) * lb)
        w = (2.0 * np.arctan2(num, den)).sum(axis=1) / (4.0 * math.pi)
        out[idx] = np.abs(w) > 0.5
    return out


def volumetric_iou(a: trimesh.Trimesh, b: trimesh.Trimesh) -> float:
    res = 14 if (len(a.faces) > 25_000 or len(b.faces) > 25_000) else 24
    lo = np.minimum(a.bounds[0], b.bounds[0])
    hi = np.maximum(a.bounds[1], b.bounds[1])
    pad = (hi - lo) * 0.02 + 1e-4
    axes = [np.linspace(lo[i] - pad[i], hi[i] + pad[i], res) for i in range(3)]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    ia, ib = winding_inside(a, grid), winding_inside(b, grid)
    union = np.count_nonzero(ia | ib)
    return float(np.count_nonzero(ia & ib) / union) if union else 0.0


def _fail(reason: str) -> dict:
    return {"passed": False, "valid_load": False, "fail_reasons": [reason], "watertight": False,
            "nm_edges": -1, "components": 0, "bbox_err": None, "chamfer": None, "iou": 0.0,
            "normal_cons": 0.0, "faces": 0, "volume": 0.0, "single_mesh": False}


def verify(cand_path: Path, ref_path: Path, expected_bbox) -> dict:
    """Return a dict of metrics and the pass flag. expected_bbox = ((xmin,ymin,zmin),(xmax,ymax,zmax))."""
    try:
        cand = load_mesh(Path(cand_path))
    except Exception as exc:  # unreadable or empty file is a plain failure
        return _fail(f"load_error: {exc}")
    ref = load_mesh(Path(ref_path))

    nan_verts = int(np.count_nonzero(~np.isfinite(cand.vertices)))
    watertight = bool(cand.is_watertight)
    nm = nonmanifold_edge_count(cand)
    comps = int(cand.body_count)

    exp_lo, exp_hi = np.array(expected_bbox[0], float), np.array(expected_bbox[1], float)
    bbox_err = float(max(np.abs(cand.bounds[0] - exp_lo).max(), np.abs(cand.bounds[1] - exp_hi).max()))
    diag = float(np.linalg.norm(ref.bounds[1] - ref.bounds[0]))

    # trimesh >= 5 ignores np.random.seed here, so the seed must be passed explicitly (Amendment 2)
    pc, fc = trimesh.sample.sample_surface(cand, N_SAMPLES, seed=SEED)
    pr, fr = trimesh.sample.sample_surface(ref, N_SAMPLES, seed=SEED + 1)
    nc, nr = cand.face_normals[fc], ref.face_normals[fr]
    d_c2r, i_c2r = cKDTree(pr).query(pc)
    d_r2c, i_r2c = cKDTree(pc).query(pr)
    chamfer = float(0.5 * (d_c2r.mean() + d_r2c.mean()))
    normal_cons = float(0.5 * (np.abs((nc * nr[i_c2r]).sum(1)).mean() + np.abs((nr * nc[i_r2c]).sum(1)).mean()))
    iou = volumetric_iou(cand, ref) if watertight else 0.0

    reasons = []
    if nan_verts:
        reasons.append(f"nan_verts={nan_verts}")
    if (not watertight) or nm > 0:
        reasons.append(f"non_manifold(watertight={watertight},nm_edges={nm})")
    if bbox_err > max(0.08, 0.03 * diag):
        reasons.append(f"bbox_err={bbox_err:.3f}")
    if chamfer > 0.025 * diag:
        reasons.append(f"chamfer={chamfer:.4f}>{0.025 * diag:.4f}")
    if iou < 0.80:
        reasons.append(f"iou={iou:.3f}<0.80")
    if normal_cons < 0.85:
        reasons.append(f"normal_cons={normal_cons:.3f}<0.85")
    return {
        "passed": not reasons, "valid_load": True, "fail_reasons": reasons, "watertight": watertight,
        "nm_edges": nm, "components": comps, "single_mesh": comps == 1, "bbox_err": bbox_err,
        "bbox_min": [float(x) for x in cand.bounds[0]], "bbox_max": [float(x) for x in cand.bounds[1]],
        "chamfer": chamfer, "iou": iou, "normal_cons": normal_cons, "faces": int(len(cand.faces)),
        "volume": float(abs(cand.volume)), "diag_ref": diag,
    }
