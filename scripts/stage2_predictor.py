#!/usr/bin/env python3
"""
Stage 2 pre-registered predictor, nested LOCTO / full-48 model freezer, and zero-retraining
Phase B evaluator (docs/stage2_protocol.md §4-5). Python stdlib + numpy only.

Subcommands
  train     Phase A (48 synthetic workloads x 24 training designs) -> 5 frozen models
            (frozen_stage2_full48.json, frozen_stage2_locto_<family>.json x 4) + summaries.
  predict   Pure inference from a baseline_features_raw.csv (instrumented `none` runs only).
  evaluate  Verify the 5 frozen models' payload_sha256 and evaluate them on Phase B without
            any retraining (Primary I/II/III, Axis 2, secondary analyses).

Leak-prevention rules enforced by construction
  * Predictor inputs z(W) come ONLY from baseline_features_raw.csv (instrumented `none` runs);
    target_runs_raw.csv is read only for the objective y(W, c) = mean log_tps(c) - mean log_tps(none).
  * A LOCTO model is built from arrays that contain only the 36 included workloads: the excluded
    family never enters standardization, model/hyperparameter selection, fitting, or baselines.
  * Frozen JSON payloads contain no timestamps/paths, so identical data gives identical bytes.

This script checks recorded data only (execution-record based evaluation); it gives no
mathematical guarantee about the measured systems.
"""

from __future__ import annotations

import os

# Single-threaded BLAS: makes the frozen bytes independent of the host core count.
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
             "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_var] = "1"

import argparse
import csv
import hashlib
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from stage2_workload_cli import ALL_32_COMBOS, HOLDOUT_8_NAMES, TRAIN_24_NAMES  # noqa: E402

# --------------------------------------------------------------------------------------
# 1. Constants (pre-registered; do not change after Phase A)
# --------------------------------------------------------------------------------------
FORMAT_VERSION = "astrolabe_stage2_predictor_v1"
LETTERS = "ABCDE"
ALL32 = list(ALL_32_COMBOS)
IDX32 = {c: i for i, c in enumerate(ALL32)}
NON_NONE_TRAIN_23 = [c for c in TRAIN_24_NAMES if c != "none"]
FAMILIES_4 = ["single_hot", "multi_hot", "zipf_skew", "long_read_mixed"]
MODEL_NAMES = ["full48"] + [f"locto_{f}" for f in FAMILIES_4]
FEAT_13 = [
    "log2_threads", "oversub_log2",
    "abort_rate", "reader_lock_wait_rate",
    "avg_read_set", "avg_write_set",
    "for_update_share", "scan_op_share",
    "abort_share_lock_fail", "first_conflict_rel_pos",
    "conflict_readonly_share",
    "conflict_top1_share", "conflict_top8_share",
]
BASIS_15 = ["A", "B", "C", "D", "E", "AB", "AC", "AD", "AE", "BC", "BD", "BE", "CD", "CE", "DE"]
BASIS_18 = BASIS_15 + ["ABC", "ABE", "ACE"]

LINEAR = "grouped_linear_ridge"
RBF = "grouped_rbf_ridge"
LAM_GRID = [1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 1000.0]
RBF_GAMMAS = [1.0 / 26.0, 1.0 / 13.0, 2.0 / 13.0]
RBF_S_PAIRS = [0.5, 1.0]
RBF_LAMS = [0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
W_LOCTO, W_LOWO = 0.7, 0.3
TIE_TOL = 1e-12
SIGMA_EPS = 1e-8
CLIP = 4.0
THETA_EPS = 1e-6
RBF_JITTER = 1e-9
TREE_MAX_DEPTH, TREE_MIN_LEAF, TREE_MIN_GAIN = 2, 4, 1e-9
COLLAPSE_Y = -4.605          # y < ln(0.01): below 1% of `none`
SIGN_MIN_ABS_DELTA = 0.05
N_BOOT, BOOT_SEED = 10000, 20261224
REQUIRED_REPS = frozenset({1, 2, 3})   # every (workload[, design]) cell needs exactly these reps

PRED_METHODS = ["a", "d", "model", "linear15", "d18", "model18"]
ALL_METHODS = ["a", "b", "c", "d", "model", "linear15", "d18", "model18"]
PAIRS = [("model", "d"), ("linear15", "d"), ("model18", "d18")]
METHOD_LABEL = {
    "a": "(a) always none", "b": "(b) best fixed design", "c": "(c) shallow tree",
    "d": "(d) design-only [15]", "model": "model = selected_primary_15",
    "linear15": "best_linear_15", "d18": "(d) design-only [18]",
    "model18": "selected_sensitivity_18",
}


def _require(cond, msg):
    if not cond:
        raise AssertionError(msg)


def _bits(c):
    return ALL_32_COMBOS[c]


def single_bit_edges():
    """80 directed single-bit additions (P, P+d, letter)."""
    name_of = {bits: name for name, bits in ALL_32_COMBOS.items()}
    edges = []
    for p in ALL32:
        for k, letter in enumerate(LETTERS):
            if _bits(p)[k] == 0:
                q = list(_bits(p))
                q[k] = 1
                edges.append((p, name_of[tuple(q)], letter))
    return edges


EDGES_80 = single_bit_edges()
_TR, _HO = set(TRAIN_24_NAMES), set(HOLDOUT_8_NAMES)
EDGES_TRAIN_46 = [e for e in EDGES_80 if e[0] in _TR and e[1] in _TR]
EDGES_HOLDOUT_6 = [e for e in EDGES_80 if e[0] in _HO and e[1] in _HO]
EDGES_CROSS_28 = [e for e in EDGES_80 if (e[0] in _TR) != (e[1] in _TR)]


def phi_matrix(designs, basis):
    """phi_m(c) = 1 iff every letter of basis term m is active in c (phi(none) = 0)."""
    out = np.zeros((len(designs), len(basis)))
    for i, c in enumerate(designs):
        active = {L for L, b in zip(LETTERS, _bits(c)) if b}
        for m, term in enumerate(basis):
            if set(term) <= active:
                out[i, m] = 1.0
    return out


_require(len(ALL32) == 32 and len(TRAIN_24_NAMES) == 24 and len(HOLDOUT_8_NAMES) == 8
         and len(NON_NONE_TRAIN_23) == 23, "design split size mismatch")
_require((len(EDGES_80), len(EDGES_TRAIN_46), len(EDGES_HOLDOUT_6), len(EDGES_CROSS_28))
         == (80, 46, 6, 28), "single-bit edge counts must be 80/46/6/28")
_require({e[2] for e in EDGES_HOLDOUT_6} == set(LETTERS), "holdout edges must cover A-E")
for _basis in (BASIS_15, BASIS_18):
    _require(np.linalg.matrix_rank(phi_matrix(NON_NONE_TRAIN_23, _basis)) == len(_basis),
             "design basis must be full rank on the 23 training designs")


# --------------------------------------------------------------------------------------
# 2. Data loading
# --------------------------------------------------------------------------------------
def _read_rows(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"required CSV not found: {path}")
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"empty CSV: {path}")
    return rows


def _mean(vals):
    return math.fsum(vals) / len(vals)


def load_baseline_features(path):
    """z(W) in R^13 = arithmetic mean over the instrumented `none` repetitions.
    Every workload must have exactly the repetitions {1, 2, 3} (no partial/interrupted runs).
    Returns (sorted wl_ids, {wl_id: family/benchmark label}, Z[n, 13])."""
    rows = _read_rows(path)
    missing = [c for c in ["wl_id", "rep"] + FEAT_13 if c not in rows[0]]
    if missing:
        raise ValueError(f"{path}: not a baseline feature CSV (missing columns {missing})")
    if "variant" in rows[0] and any(r["variant"] != "none" for r in rows):
        raise ValueError(f"{path}: predictor features must come from `none` runs only")
    acc, group, reps = {}, {}, {}
    for r in rows:
        rep = int(r["rep"])
        seen = reps.setdefault(r["wl_id"], set())
        if rep in seen:
            raise ValueError(f"{path}: duplicate row for workload {r['wl_id']} rep {rep}")
        seen.add(rep)
        acc.setdefault(r["wl_id"], []).append([float(r[c]) for c in FEAT_13])
        label = r.get("family") or r.get("benchmark") or ""
        if group.setdefault(r["wl_id"], label) != label:
            raise ValueError(f"{path}: inconsistent family/benchmark label for {r['wl_id']}")
    wl_ids = sorted(acc)
    for w in wl_ids:
        if reps[w] != REQUIRED_REPS:
            raise ValueError(f"{path}: workload {w} has repetitions {sorted(reps[w])}, "
                             f"expected exactly {sorted(REQUIRED_REPS)}")
    Z = np.array([[_mean([rep[j] for rep in acc[w]]) for j in range(len(FEAT_13))]
                  for w in wl_ids])
    if not np.isfinite(Z).all():
        raise ValueError(f"{path}: non-finite feature value")
    return wl_ids, group, Z


class Targets:
    """Objective-side runs: ell(W, c) = mean_r log_tps, y(W, c) = ell(W, c) - ell(W, none)."""

    def __init__(self, path):
        rows = _read_rows(path)
        missing = [c for c in ("wl_id", "variant", "rep", "log_tps") if c not in rows[0]]
        if missing:
            raise ValueError(f"{path}: not a target-run CSV (missing columns {missing})")
        self.path = str(path)
        self.rep_log, self.group, self.l1 = {}, {}, {}
        n_inconsistent = 0
        for r in rows:
            if r["variant"] not in ALL_32_COMBOS:
                raise ValueError(f"{path}: unknown variant {r['variant']!r}")
            key, rep, v = (r["wl_id"], r["variant"]), int(r["rep"]), float(r["log_tps"])
            if not math.isfinite(v):
                raise ValueError(f"{path}: non-finite log_tps for {key} rep {rep}")
            cell = self.rep_log.setdefault(key, {})
            if rep in cell:
                raise ValueError(f"{path}: duplicate row for {key} rep {rep}")
            cell[rep] = v
            label = r.get("family") or r.get("benchmark") or ""
            if self.group.setdefault(r["wl_id"], label) != label:
                raise ValueError(f"{path}: inconsistent family/benchmark label for {r['wl_id']}")
            if (r.get("bomb_l1_commits") or "").strip():
                self.l1.setdefault(key, []).append(int(float(r["bomb_l1_commits"])))
            if r.get("commits") and r.get("extime"):
                expect = math.log(max(1.0, float(r["commits"]) / float(r["extime"])))
                n_inconsistent += abs(expect - v) > 1e-6
        if n_inconsistent:
            print(f"WARNING: {path}: {n_inconsistent} rows where log_tps != "
                  f"ln(max(1, commits/extime)); the log_tps column is used as specified.",
                  file=sys.stderr)
        self.wl_ids = sorted(self.group)
        self.variants = sorted({k[1] for k in self.rep_log})

    def ell(self, wl, c):
        if (wl, c) not in self.rep_log:
            raise ValueError(f"{self.path}: no runs for workload {wl} design {c}")
        return _mean(list(self.rep_log[(wl, c)].values()))

    def y(self, wl, c):
        return 0.0 if c == "none" else self.ell(wl, c) - self.ell(wl, "none")

    def y_split(self, wl, c):
        """(y from the first repetition, y from the remaining repetitions), each normalized by
        the same-phase `none` of the same repetition subset; None if not available."""
        a, b = self.rep_log.get((wl, c)), self.rep_log.get((wl, "none"))
        if not a or not b or set(a) != set(b) or len(a) < 2:
            return None
        if c == "none":
            return 0.0, 0.0
        first, rest = min(a), sorted(a)[1:]
        return (a[first] - b[first],
                _mean([a[r] for r in rest]) - _mean([b[r] for r in rest]))

    def require_designs(self, wl_ids, designs):
        """Every (workload, design) cell must exist with exactly the repetitions {1, 2, 3}."""
        for w in wl_ids:
            for c in designs:
                if (w, c) not in self.rep_log:
                    raise ValueError(f"{self.path}: missing runs for workload {w} design {c}")
                reps = set(self.rep_log[(w, c)].keys())
                if reps != REQUIRED_REPS:
                    raise ValueError(
                        f"{self.path}: workload {w} design {c} has repetitions {sorted(reps)}, "
                        f"expected exactly {sorted(REQUIRED_REPS)}")


def build_y(wl_ids, sources):
    """Assemble Y[n, 32] (NaN = not measured) plus the split-repetition pair (Y_first, Y_rest)
    from [(Targets, designs)]; each design is normalized by its own phase's `none`."""
    shape = (len(wl_ids), len(ALL32))
    Y, Y1, Y2 = (np.full(shape, np.nan) for _ in range(3))
    for tg, designs in sources:
        tg.require_designs(wl_ids, list(designs) + ["none"])
        for i, w in enumerate(wl_ids):
            for c in designs:
                j = IDX32[c]
                Y[i, j] = tg.y(w, c)
                s = tg.y_split(w, c)
                if s is not None:
                    Y1[i, j], Y2[i, j] = s
    return Y, Y1, Y2


# --------------------------------------------------------------------------------------
# 3. Closed-form shrinkage-to-(d) models
# --------------------------------------------------------------------------------------
def standardize(Z, mu, sd, clip):
    active = sd >= SIGMA_EPS
    out = np.zeros(Z.shape)
    out[:, active] = (Z[:, active] - mu[active]) / sd[active]
    return np.clip(out, -CLIP, CLIP) if clip else out


def rbf_kernel(U, V, gamma):
    d2 = ((U[:, None, :] - V[None, :, :]) ** 2).sum(axis=2)
    return np.exp(-gamma * d2)


def center_test_kernel(k_star, k_train_col_mean):
    """k~_* = H (k_* - (1/N) K 1), row-wise for k_star[n_test, N]."""
    kc = k_star - k_train_col_mean[None, :]
    return kc - kc.mean(axis=1, keepdims=True)


class TrainSet:
    """Everything that depends only on (training workloads, basis): scaler, theta0, Gram terms."""

    def __init__(self, Z, Y23, basis):
        self.basis, self.B, self.N = list(basis), len(basis), Z.shape[0]
        self.mu = Z.mean(axis=0)
        self.sd = np.sqrt(((Z - self.mu) ** 2).mean(axis=0))          # ddof = 0
        self.Zs = standardize(Z, self.mu, self.sd, clip=False)        # unclipped on train
        self.Phi = phi_matrix(NON_NONE_TRAIN_23, basis)               # 23 x B
        self.PtP = self.Phi.T @ self.Phi
        ybar = Y23.mean(axis=0)
        self.Yc = Y23 - ybar
        self.theta0 = np.linalg.solve(self.PtP + THETA_EPS * np.eye(self.B), self.Phi.T @ ybar)
        self.ZtZ = self.Zs.T @ self.Zs
        self.rhs_lin = self.Zs.T @ self.Yc @ self.Phi                 # 13 x B
        self.rhs_rbf = self.Yc @ self.Phi                             # N x B
        self._kernels = {}

    def kernel(self, gamma):
        if gamma not in self._kernels:
            K = rbf_kernel(self.Zs, self.Zs, gamma)
            H = np.eye(self.N) - np.full((self.N, self.N), 1.0 / self.N)
            Kc = H @ K @ H
            kcm = K.mean(axis=0)                                      # (1/N) K 1
            _require(np.abs(center_test_kernel(K, kcm) - Kc).max() < 1e-10,
                     "centered test kernel does not reproduce H K H on training points")
            self._kernels[gamma] = (Kc, kcm)
        return self._kernels[gamma]


def fit_linear(ts, lam_main, lam_pair):
    """Beta[13, B]; v = Beta.reshape(-1) (index j * B + m) solves
    (kron(ZtZ, PtP) + kron(I_13, diag(lam_vec))) v = (Zs^T Yc Phi).reshape(-1)."""
    nf = ts.Zs.shape[1]
    lam_vec = np.array([lam_main if len(t) == 1 else lam_pair for t in ts.basis])
    hess = np.kron(ts.ZtZ, ts.PtP)
    hess[np.diag_indices_from(hess)] += np.tile(lam_vec, nf)   # == kron(I_13, diag(lam_vec))
    beta = np.linalg.solve(hess, ts.rhs_lin.reshape(-1)).reshape(nf, ts.B)
    grad = ts.Zs.T @ (ts.Zs @ beta @ ts.Phi.T - ts.Yc) @ ts.Phi + beta * lam_vec[None, :]
    _require(np.abs(grad).max() <= 1e-8 * (1.0 + np.abs(ts.rhs_lin).max()),
             "grouped_linear_ridge: stationarity (gradient = 0) check failed")
    return {"beta": beta}


def fit_rbf(ts, gamma, s_pair, lam):
    """A[N, B]; v = A.reshape(-1) (index i * B + m) solves
    (kron(K~, PtP) + kron(I_N, diag(lam / s_vec^2)) + 1e-9 I) v = (Yc Phi).reshape(-1)."""
    Kc, kcm = ts.kernel(gamma)
    s_vec = np.array([1.0 if len(t) == 1 else s_pair for t in ts.basis])
    pen = lam / s_vec ** 2
    mat = np.kron(Kc, ts.PtP)
    mat[np.diag_indices_from(mat)] += np.tile(pen, ts.N)       # == kron(I_N, diag(pen))
    mat[np.diag_indices_from(mat)] += RBF_JITTER
    alpha = np.linalg.solve(mat, ts.rhs_rbf.reshape(-1)).reshape(ts.N, ts.B)
    resid = Kc @ alpha @ ts.PtP + alpha * (pen + RBF_JITTER)[None, :] - ts.rhs_rbf
    _require(np.abs(resid).max() <= 1e-8 * (1.0 + np.abs(ts.rhs_rbf).max()),
             "grouped_rbf_ridge: dual linear-system residual check failed")
    alpha = alpha - alpha.mean(axis=0, keepdims=True)          # A <- H A (minimum dual norm)
    return {"alpha": alpha, "z_train": ts.Zs, "k_train_col_mean": kcm}


def fit_candidate(ts, cand):
    """Model parameter dict (numpy arrays); the same dict layout is stored in the frozen JSON."""
    hp = cand["hyperparams"]
    if cand["model_type"] == LINEAR:
        fitted = fit_linear(ts, hp["lam_main"], hp["lam_pair"])
    else:
        fitted = fit_rbf(ts, hp["gamma"], hp["s_pair"], hp["lam"])
    params = {"model_type": cand["model_type"], "hyperparams": dict(hp),
              "feature_names": list(FEAT_13), "basis_names": list(ts.basis),
              "scaler_mean": ts.mu, "scaler_std": ts.sd, "theta0": ts.theta0}
    params.update(fitted)
    return params


def predict_from_params(params, Z_raw, designs):
    """y_hat[n, len(designs)] = sum_m phi_m(c) (theta0_m + g_m(clip(z~))); exactly 0 for `none`.
    Single prediction path for inner CV (numpy params) and frozen JSON (list params)."""
    arr = lambda k: np.asarray(params[k], dtype=float)  # noqa: E731
    _require(list(params["feature_names"]) == FEAT_13, "frozen model feature list mismatch")
    Z_raw = np.atleast_2d(np.asarray(Z_raw, dtype=float))
    Zs = standardize(Z_raw, arr("scaler_mean"), arr("scaler_std"), clip=True)
    if params["model_type"] == LINEAR:
        G = Zs @ arr("beta")
    elif params["model_type"] == RBF:
        k_star = rbf_kernel(Zs, arr("z_train"), float(params["hyperparams"]["gamma"]))
        G = center_test_kernel(k_star, arr("k_train_col_mean")) @ arr("alpha")
    else:
        raise ValueError(f"unknown model_type {params['model_type']!r}")
    W = arr("theta0")[None, :] + G
    Y = W @ phi_matrix(designs, params["basis_names"]).T
    for j, c in enumerate(designs):
        if c == "none":
            Y[:, j] = 0.0
    return Y


def candidate_grid():
    cands = [{"model_type": LINEAR, "hyperparams": {"lam_main": lm, "lam_pair": lp}}
             for lm in LAM_GRID for lp in LAM_GRID]
    cands += [{"model_type": RBF,
               "hyperparams": {"gamma": g, "s_main": 1.0, "s_pair": s, "lam": lam}}
              for g in RBF_GAMMAS for s in RBF_S_PAIRS for lam in RBF_LAMS]
    _require(len(cands) == 85, "candidate grid must have 49 + 36 = 85 points")
    return cands


def inner_cv(Z, Y23, fams, basis):
    """Inner LOCTO + LOWO CV over the given (outer-training) workloads only.
    Returns the 85 candidates with cv_rmse_locto, cv_rmse_lowo, cv_score."""
    n = Z.shape[0]
    t24 = {c: i for i, c in enumerate(TRAIN_24_NAMES)}
    Y24 = np.zeros((n, len(TRAIN_24_NAMES)))
    for k, c in enumerate(NON_NONE_TRAIN_23):
        Y24[:, t24[c]] = Y23[:, k]
    hi = [t24[q] for _, q, _ in EDGES_TRAIN_46]
    lo = [t24[p] for p, _, _ in EDGES_TRAIN_46]
    d_act = Y24[:, hi] - Y24[:, lo]
    fam_arr = np.array(fams)
    fam_list = [f for f in FAMILIES_4 if f in set(fams)]
    _require(len(fam_list) >= 2, "inner LOCTO CV needs at least 2 families")
    everyone = np.arange(n)
    schemes = {
        "locto": [(everyone[fam_arr != f], everyone[fam_arr == f]) for f in fam_list],
        "lowo": [(everyone[everyone != i], everyone[everyone == i]) for i in range(n)],
    }
    cands = candidate_grid()
    rmse = {}
    for scheme, folds in schemes.items():
        sse, cnt = np.zeros(len(cands)), 0
        for tr, te in folds:
            ts = TrainSet(Z[tr], Y23[tr], basis)       # scaler/kernel stats from inner-train only
            for ci, cand in enumerate(cands):
                yhat = predict_from_params(fit_candidate(ts, cand), Z[te], TRAIN_24_NAMES)
                err = (yhat[:, hi] - yhat[:, lo]) - d_act[te]
                sse[ci] += float((err ** 2).sum())
            cnt += len(te) * len(hi)
        _require(cnt == n * len(hi), "every workload must be held out exactly once")
        rmse[scheme] = np.sqrt(sse / cnt)
    for ci, cand in enumerate(cands):
        cand["cv_rmse_locto"] = float(rmse["locto"][ci])
        cand["cv_rmse_lowo"] = float(rmse["lowo"][ci])
        cand["cv_score"] = W_LOCTO * cand["cv_rmse_locto"] + W_LOWO * cand["cv_rmse_lowo"]
    return cands


def pick_best(cands):
    """Minimum score; ties within 1e-12 -> linear over rbf; linear: larger lam_pair, then larger
    lam_main; rbf: larger lam, then smaller gamma, then smaller s_pair."""
    smin = min(c["cv_score"] for c in cands)
    tied = [c for c in cands if c["cv_score"] - smin <= TIE_TOL]

    def key(c):
        hp = c["hyperparams"]
        if c["model_type"] == LINEAR:
            return (0, -hp["lam_pair"], -hp["lam_main"], 0.0)
        return (1, -hp["lam"], hp["gamma"], hp["s_pair"])

    return min(tied, key=key)


# --------------------------------------------------------------------------------------
# 4. Baselines (b), (c) and selection helpers
# --------------------------------------------------------------------------------------
def argmax_lex(names, values):
    """Arg-max design; exact ties -> lexicographically smallest design code."""
    best = None
    for i in sorted(range(len(names)), key=lambda k: names[k]):
        if best is None or values[i] > values[best]:
            best = i
    return names[best]


def _best_design(Y24_rows):
    sums = Y24_rows.sum(axis=0)
    c = argmax_lex(TRAIN_24_NAMES, sums)
    return c, float(sums[TRAIN_24_NAMES.index(c)])


def build_tree(Z, Y24, rows, depth=0):
    """Greedy depth<=2, min-leaf>=4 tree on the raw 13 features maximizing the total training
    log-speedup sum_leaf max_c sum_{W in leaf} y(W, c)."""
    design, total = _best_design(Y24[rows])
    leaf = {"leaf": True, "design": design, "n_train": int(len(rows)), "train_sum_y": total}
    if depth >= TREE_MAX_DEPTH or len(rows) < 2 * TREE_MIN_LEAF:
        return leaf
    best = None
    for j in range(Z.shape[1]):
        col = Z[rows, j]
        vals = np.unique(col)
        for k in range(len(vals) - 1):
            thr = 0.5 * (float(vals[k]) + float(vals[k + 1]))
            left = col <= thr
            n_left = int(left.sum())
            if n_left < TREE_MIN_LEAF or len(rows) - n_left < TREE_MIN_LEAF:
                continue
            gain = _best_design(Y24[rows[left]])[1] + _best_design(Y24[rows[~left]])[1] - total
            # ascending (feat_idx, thresh) + strict improvement = pre-registered tie-break
            if gain > TREE_MIN_GAIN and (best is None or gain > best[0] + 1e-12):
                best = (gain, j, thr, left)
    if best is None:
        return leaf
    gain, j, thr, left = best
    return {"leaf": False, "feat_idx": int(j), "feat_name": FEAT_13[j], "thresh": float(thr),
            "gain": float(gain), "n_train": int(len(rows)),
            "left": build_tree(Z, Y24, rows[left], depth + 1),
            "right": build_tree(Z, Y24, rows[~left], depth + 1)}


def tree_predict(node, z):
    while not node["leaf"]:
        node = node["left"] if z[node["feat_idx"]] <= node["thresh"] else node["right"]
    return node["design"]


def tree_text(node, indent=""):
    if node["leaf"]:
        return [f"{indent}-> {node['design']} (n_train={node['n_train']}, "
                f"train_sum_y={node['train_sum_y']:.4f})"]
    out = [f"{indent}if {node['feat_name']} <= {node['thresh']:.6g}:"]
    out += tree_text(node["left"], indent + "    ")
    out += [f"{indent}else:"] + tree_text(node["right"], indent + "    ")
    return out


# --------------------------------------------------------------------------------------
# 5. Frozen model (de)serialization
# --------------------------------------------------------------------------------------
def to_builtin(o):
    if isinstance(o, dict):
        return {str(k): to_builtin(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [to_builtin(v) for v in o]
    if isinstance(o, np.ndarray):
        return to_builtin(o.tolist())
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    return o


def nan_to_none(o):
    if isinstance(o, dict):
        return {k: nan_to_none(v) for k, v in o.items()}
    if isinstance(o, list):
        return [nan_to_none(v) for v in o]
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def payload_sha256(payload):
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def write_frozen(path, payload):
    payload = to_builtin(payload)
    text = canonical_json({"payload": payload, "payload_sha256": payload_sha256(payload)})
    Path(path).write_text(text + "\n")
    return payload_sha256(payload)


def load_frozen(path):
    """Load a frozen model and verify payload_sha256 (ValueError on any mismatch)."""
    obj = json.loads(Path(path).read_text())
    if not isinstance(obj, dict) or set(obj) != {"payload", "payload_sha256"}:
        raise ValueError(f"{path}: not a frozen Stage 2 model JSON")
    actual = payload_sha256(obj["payload"])
    if actual != obj["payload_sha256"]:
        raise ValueError(f"{path}: payload_sha256 mismatch (stored {obj['payload_sha256']}, "
                         f"recomputed {actual}); refusing to use a modified frozen model")
    if obj["payload"].get("format_version") != FORMAT_VERSION:
        raise ValueError(f"{path}: unsupported format_version")
    return obj["payload"]


def train_data_sha256(wl_ids, Z, Y23):
    blob = {"wl_ids": list(wl_ids), "features": FEAT_13, "designs": NON_NONE_TRAIN_23,
            "z": Z.tolist(), "y": Y23.tolist()}
    return hashlib.sha256(canonical_json(blob).encode("utf-8")).hexdigest()


def build_frozen_payload(name, excluded, wl_ids, fams, Z, Y23):
    """Nested selection + refit using ONLY the given (outer-training) workloads."""
    n = len(wl_ids)
    models, cv_tables = {}, {}
    for basis, keys in ((BASIS_15, ("selected_primary_15", "best_linear_15")),
                        (BASIS_18, ("selected_sensitivity_18",))):
        cands = inner_cv(Z, Y23, fams, basis)
        ts = TrainSet(Z, Y23, basis)
        picks = [pick_best(cands)]
        if len(keys) == 2:
            picks.append(pick_best([c for c in cands if c["model_type"] == LINEAR]))
        for key, cand in zip(keys, picks):
            entry = fit_candidate(ts, cand)
            entry.update({k: cand[k] for k in ("cv_score", "cv_rmse_locto", "cv_rmse_lowo")})
            models[key] = entry
        cv_tables[f"candidates_{len(basis)}"] = cands
        models[f"d_{len(basis)}"] = {"basis_names": list(basis), "theta0": ts.theta0}
    Y24 = np.zeros((n, len(TRAIN_24_NAMES)))
    for k, c in enumerate(NON_NONE_TRAIN_23):
        Y24[:, TRAIN_24_NAMES.index(c)] = Y23[:, k]
    payload = {
        "format_version": FORMAT_VERSION,
        "model_name": name,
        "excluded_family": excluded,
        "train_families": [f for f in FAMILIES_4 if f in set(fams)],
        "train_wl_ids": list(wl_ids),
        "n_train_workloads": n,
        "train_data_sha256": train_data_sha256(wl_ids, Z, Y23),
        "feature_names": list(FEAT_13),
        "train_designs": list(TRAIN_24_NAMES),
        "holdout_designs": list(HOLDOUT_8_NAMES),
        "selection_rule": {
            "score": "0.7 * rmse_locto + 0.3 * rmse_lowo (pooled Delta-RMSE, 46 edges/workload)",
            "n_candidates": 85, "tie_tolerance": TIE_TOL,
            "inner_locto_folds": len(set(fams)), "inner_lowo_folds": n,
            "standardization": {"ddof": 0, "sigma_min": SIGMA_EPS, "test_clip": CLIP},
        },
        "selected_primary_15": models["selected_primary_15"],
        "best_linear_15": models["best_linear_15"],
        "selected_sensitivity_18": models["selected_sensitivity_18"],
        "baselines": {
            "a": {"design": "none"},
            "b": {"design": _best_design(Y24)[0],
                  "train_mean_y": {c: float(v) for c, v in zip(TRAIN_24_NAMES, Y24.mean(axis=0))}},
            "c": {"feature_names": list(FEAT_13), "max_depth": TREE_MAX_DEPTH,
                  "min_leaf": TREE_MIN_LEAF, "tree": build_tree(Z, Y24, np.arange(n))},
            "d_15": models["d_15"],
            "d_18": models["d_18"],
        },
    }
    return to_builtin(payload), to_builtin(cv_tables)


def predict_bundle(payload, Z_raw):
    """All methods' predictions (n x 32) and the fixed choices of (b), (c) from one frozen model."""
    n = Z_raw.shape[0]
    base = payload["baselines"]
    pred = {"a": np.zeros((n, len(ALL32)))}
    for key, m in (("model", "selected_primary_15"), ("linear15", "best_linear_15"),
                   ("model18", "selected_sensitivity_18")):
        pred[key] = predict_from_params(payload[m], Z_raw, ALL32)
    for key, d in (("d", "d_15"), ("d18", "d_18")):
        row = phi_matrix(ALL32, base[d]["basis_names"]) @ np.asarray(base[d]["theta0"], float)
        pred[key] = np.tile(row, (n, 1))
    choice = {"b": [base["b"]["design"]] * n,
              "c": [tree_predict(base["c"]["tree"], z) for z in Z_raw]}
    return {"pred": pred, "choice": choice}


def concat_bundles(bundles):
    return {"pred": {m: np.vstack([b["pred"][m] for b in bundles]) for m in PRED_METHODS},
            "choice": {m: sum((b["choice"][m] for b in bundles), []) for m in ("b", "c")}}


def subset_bundle(bundle, rows):
    return {"pred": {m: v[rows] for m, v in bundle["pred"].items()},
            "choice": {m: [v[i] for i in rows] for m, v in bundle["choice"].items()}}


# --------------------------------------------------------------------------------------
# 6. Metrics (Delta-RMSE, y-RMSE, regret, Spearman, sign accuracy, bootstrap CIs)
# --------------------------------------------------------------------------------------
def _ci95(samples):
    samples = samples[np.isfinite(samples)]
    if samples.size == 0:
        return [float("nan"), float("nan")]
    lo, hi = np.percentile(samples, [2.5, 97.5])
    return [float(lo), float(hi)]


def rmse_block(errs, boot_idx):
    """errs: {method: err[n_wl, k]}. Point RMSEs + paired workload-block bootstrap of
    RMSE(m) - RMSE(ref) and the reduction rate for each (m, ref) in PAIRS."""
    sq = {m: (e ** 2).sum(axis=1) for m, e in errs.items()}
    n, k = next(iter(errs.values())).shape
    tot = n * k
    out = {"n": tot, "rmse": {m: float(math.sqrt(v.sum() / tot)) for m, v in sq.items()}}
    for m, ref in PAIRS:
        rm, rr = out["rmse"][m], out["rmse"][ref]
        bm = np.sqrt(sq[m][boot_idx].sum(axis=1) / tot)
        br = np.sqrt(sq[ref][boot_idx].sum(axis=1) / tot)
        with np.errstate(divide="ignore", invalid="ignore"):
            red = 100.0 * (1.0 - bm / br)
        out[f"{m}_vs_{ref}"] = {
            "rmse_diff": rm - rr,
            "reduction_pct": 100.0 * (1.0 - rm / rr) if rr > 0 else float("nan"),
            "rmse_diff_ci95": _ci95(bm - br),
            "reduction_pct_ci95": _ci95(red),
        }
    return out


def masked_rmse(errs, mask):
    """Collapse (mask) vs non-collapse RMSE breakdown; point estimates only."""
    out = {"n_collapse": int(mask.sum()), "n_non_collapse": int((~mask).sum()),
           "rmse_collapse": {}, "rmse_non_collapse": {}}
    for m, e in errs.items():
        for key, sel in (("rmse_collapse", mask), ("rmse_non_collapse", ~mask)):
            out[key][m] = float(math.sqrt((e[sel] ** 2).mean())) if sel.any() else float("nan")
    return out


def avg_ranks(x):
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x))
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and x[order[j + 1]] == x[order[i]]:
            j += 1
        ranks[order[i:j + 1]] = 0.5 * (i + j) + 1.0
        i = j + 1
    return ranks


def spearman(x, y):
    rx, ry = avg_ranks(x), avg_ranks(y)
    if rx.std() == 0 or ry.std() == 0:
        return float("nan")
    return float(np.corrcoef(rx, ry)[0, 1])


def compute_metrics(wl_ids, Yact, bundle, y_sets, edge_sets, regret_sets, split=None):
    """Yact[n, 32] (NaN = unmeasured). y_sets {name: designs}; edge_sets {name: edges};
    regret_sets {name: (candidates for predictive methods, oracle designs, include (b)/(c))}.
    One fixed bootstrap index matrix per call keeps every comparison paired by workload."""
    n = len(wl_ids)
    boot_idx = np.random.default_rng(BOOT_SEED).integers(0, n, size=(N_BOOT, n))
    P = bundle["pred"]
    collapse_cell = np.nan_to_num(Yact, nan=0.0) < COLLAPSE_Y
    out = {"n_workloads": n, "delta": {}, "y": {}, "regret": {}}
    selection_rows = []

    for name, edges in edge_sets.items():
        hi, lo = [IDX32[q] for _, q, _ in edges], [IDX32[p] for p, _, _ in edges]
        d_act = Yact[:, hi] - Yact[:, lo]
        _require(np.isfinite(d_act).all(), f"edge set {name}: unmeasured cell")
        d_pred = {m: P[m][:, hi] - P[m][:, lo] for m in PRED_METHODS}
        errs = {m: d_pred[m] - d_act for m in PRED_METHODS}
        ent = {"n_edges_per_wl": len(edges), "overall": rmse_block(errs, boot_idx), "by_mod": {}}
        for letter in LETTERS:
            cols = [k for k, e in enumerate(edges) if e[2] == letter]
            if cols:
                ent["by_mod"][letter] = rmse_block({m: e[:, cols] for m, e in errs.items()},
                                                   boot_idx)
        sub = np.abs(d_act) >= SIGN_MIN_ABS_DELTA
        ent["sign_acc"] = {"n_substantive": int(sub.sum()), "acc": {
            m: (float((np.sign(d_pred[m][sub]) == np.sign(d_act[sub])).mean())
                if sub.any() else float("nan")) for m in PRED_METHODS if m != "a"}}
        ent["collapse"] = masked_rmse(errs, collapse_cell[:, hi] | collapse_cell[:, lo])
        out["delta"][name] = ent

    for name, designs in y_sets.items():
        cols = [IDX32[c] for c in designs if c != "none"]
        _require(np.isfinite(Yact[:, cols]).all(), f"y set {name}: unmeasured cell")
        errs = {m: P[m][:, cols] - Yact[:, cols] for m in PRED_METHODS}
        out["y"][name] = {"n_designs": len(cols), "overall": rmse_block(errs, boot_idx),
                          "collapse": masked_rmse(errs, collapse_cell[:, cols])}

    for name, (cand, oracle, with_bc) in regret_sets.items():
        ci, oi = [IDX32[c] for c in cand], [IDX32[c] for c in oracle]
        _require(np.isfinite(Yact[:, oi]).all(), f"regret set {name}: unmeasured cell")
        oracle_val = Yact[:, oi].max(axis=1)
        choices = {"a": ["none"] * n}
        for m in PRED_METHODS[1:]:
            choices[m] = [argmax_lex(cand, P[m][i, ci]) for i in range(n)]
        if with_bc:
            choices["b"], choices["c"] = list(bundle["choice"]["b"]), list(bundle["choice"]["c"])
        pick = lambda Y, ch: np.array([Y[i, IDX32[c]] for i, c in enumerate(ch)])  # noqa: E731
        reg = {}
        for m, ch in choices.items():
            y_ch = pick(Yact, ch)
            _require(np.isfinite(y_ch).all(), f"regret set {name}: {m} chose an unmeasured design")
            reg[m] = 100.0 * (1.0 - np.exp(y_ch - oracle_val))
        methods = [m for m in ALL_METHODS if m in reg]
        ent = {"n_candidates": len(cand), "n_oracle": len(oracle),
               "methods": {m: {"mean": float(reg[m].mean()), "max": float(reg[m].max()),
                               "within2_rate": float((reg[m] <= 2.0).mean())} for m in methods},
               "mean_diff": {}, "spearman": {}, "split_rep_mean": None}
        for m, others in (("model", ("a", "b", "c", "d")), ("model18", ("d18",))):
            for o in others:
                if o in reg:
                    diff = reg[m] - reg[o]
                    ent["mean_diff"][f"{m}_minus_{o}"] = {
                        "diff": float(diff.mean()), "ci95": _ci95(diff[boot_idx].mean(axis=1))}
        for m in PRED_METHODS[1:]:
            rho = np.array([spearman(P[m][i, oi], Yact[i, oi]) for i in range(n)])
            ent["spearman"][m] = float(np.nanmean(rho)) if np.isfinite(rho).any() else float("nan")
        if split is not None:
            Y1, Y2 = split
            ok = np.isfinite(Y1[:, oi]).all() and np.isfinite(Y2[:, oi]).all() and all(
                np.isfinite(pick(Y2, ch)).all() for ch in choices.values())
            if ok:   # oracle design chosen on the first repetition, all outcomes on the rest
                o2 = pick(Y2, [argmax_lex(oracle, Y1[i, oi]) for i in range(n)])
                ent["split_rep_mean"] = {
                    m: float((100.0 * (1.0 - np.exp(pick(Y2, choices[m]) - o2))).mean())
                    for m in methods}
        out["regret"][name] = ent
        for m in methods:
            for i, w in enumerate(wl_ids):
                selection_rows.append({"wl_id": w, "regret_set": name, "method": m,
                                       "chosen": choices[m][i], "regret_pct": float(reg[m][i])})
    return out, selection_rows


# --------------------------------------------------------------------------------------
# 7. Markdown rendering
# --------------------------------------------------------------------------------------
def _f(x, nd=4):
    return "n/a" if x is None or not math.isfinite(x) else f"{x:.{nd}f}"


def _ci(ci, nd=4):
    return f"[{_f(ci[0], nd)}, {_f(ci[1], nd)}]"


def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out + [""]


def _vs_lines(rb, what):
    out = []
    for m, ref in PAIRS:
        v = rb[f"{m}_vs_{ref}"]
        out.append(f"- {what}: {METHOD_LABEL[m]} vs {METHOD_LABEL[ref]}: reduction "
                   f"{_f(v['reduction_pct'], 2)}% (95% CI {_ci(v['reduction_pct_ci95'], 2)}), "
                   f"RMSE diff {_f(v['rmse_diff'])} (95% CI {_ci(v['rmse_diff_ci95'])})")
    return out + [""]


def _collapse_lines(c):
    rows = [[METHOD_LABEL[m], _f(c["rmse_collapse"][m]), _f(c["rmse_non_collapse"][m])]
            for m in PRED_METHODS]
    return md_table([f"method (collapse y < {COLLAPSE_Y}: n = {c['n_collapse']}; "
                     f"non-collapse: n = {c['n_non_collapse']})",
                     "RMSE collapse", "RMSE non-collapse"], rows)


def render_metrics_md(title, M, level="###"):
    L = [f"{level} {title} (n = {M['n_workloads']} workloads)", ""]
    for name, ent in M["delta"].items():
        ov = ent["overall"]
        L += [f"**Delta-RMSE, edge set `{name}`** ({ent['n_edges_per_wl']} edges/workload, "
              f"{ov['n']} total; sign accuracy on |Delta_actual| >= {SIGN_MIN_ABS_DELTA}: "
              f"n = {ent['sign_acc']['n_substantive']})", ""]
        L += md_table(["method", "Delta-RMSE", "sign accuracy"],
                      [[METHOD_LABEL[m], _f(ov["rmse"][m]), _f(ent["sign_acc"]["acc"].get(m), 3)]
                       for m in PRED_METHODS])
        L += _vs_lines(ov, "Delta-RMSE")
        L += md_table(["mod", "n", "(d) [15]", "model", "reduction %", "95% CI (reduction %)",
                       "95% CI (RMSE diff)"],
                      [[k, rb["n"], _f(rb["rmse"]["d"]), _f(rb["rmse"]["model"]),
                        _f(rb["model_vs_d"]["reduction_pct"], 2),
                        _ci(rb["model_vs_d"]["reduction_pct_ci95"], 2),
                        _ci(rb["model_vs_d"]["rmse_diff_ci95"])]
                       for k, rb in ent["by_mod"].items()])
        L += _collapse_lines(ent["collapse"])
    for name, ent in M["y"].items():
        ov = ent["overall"]
        L += [f"**y-RMSE, design set `{name}`** ({ent['n_designs']} non-none designs/workload, "
              f"{ov['n']} cells)", ""]
        L += md_table(["method", "y-RMSE"],
                      [[METHOD_LABEL[m], _f(ov["rmse"][m])] for m in PRED_METHODS])
        L += _vs_lines(ov, "y-RMSE")
        L += _collapse_lines(ent["collapse"])
    for name, ent in M["regret"].items():
        L += [f"**Selection, set `{name}`** ({ent['n_candidates']} candidates for predictive "
              f"methods; oracle over {ent['n_oracle']} designs)", ""]
        sp = ent["split_rep_mean"] or {}
        L += md_table(["method", "Mean Regret %", "Max Regret %", "within 2% rate",
                       "Spearman rho", "split-rep Mean Regret %"],
                      [[METHOD_LABEL[m], _f(v["mean"], 3), _f(v["max"], 3),
                        _f(v["within2_rate"], 3), _f(ent["spearman"].get(m), 3),
                        _f(sp.get(m), 3)] for m, v in ent["methods"].items()])
        for k, v in ent["mean_diff"].items():
            L.append(f"- Mean Regret diff `{k}`: {_f(v['diff'], 3)} pt "
                     f"(95% CI {_ci(v['ci95'], 3)})")
        L.append("")
    return L


def render_groups_md(title, groups):
    """One compact row per group (first edge / y / regret set); full detail stays in the JSON."""
    first = next(iter(groups.values()))
    ek, yk, rk = (next(iter(first[s])) for s in ("delta", "y", "regret"))
    methods = list(first["regret"][rk]["methods"])
    rows = []
    for g, M in groups.items():
        d, y = M["delta"][ek]["overall"], M["y"][yk]["overall"]
        rows.append([g, M["n_workloads"], _f(d["rmse"]["d"]), _f(d["rmse"]["model"]),
                     f"{_f(d['model_vs_d']['reduction_pct'], 2)} "
                     f"{_ci(d['model_vs_d']['reduction_pct_ci95'], 2)}",
                     _f(y["rmse"]["d"]), _f(y["rmse"]["model"]),
                     f"{_f(y['model_vs_d']['reduction_pct'], 2)} "
                     f"{_ci(y['model_vs_d']['reduction_pct_ci95'], 2)}"]
                    + [_f(M["regret"][rk]["methods"][m]["mean"], 3) for m in methods])
    L = [f"### {title} (Delta edges `{ek}`, y designs `{yk}`, Mean Regret % on `{rk}`)", ""]
    return L + md_table(["group", "n", "Delta-RMSE (d)", "Delta-RMSE model", "red. % [95% CI]",
                         "y-RMSE (d)", "y-RMSE model", "red. % [95% CI]"]
                        + [f"regret {m}" for m in methods], rows)


def _model_desc(m):
    hp = ", ".join(f"{k}={v:.6g}" for k, v in sorted(m["hyperparams"].items()))
    return f"{m['model_type']}({hp})"


# --------------------------------------------------------------------------------------
# 8. train
# --------------------------------------------------------------------------------------
def load_phase_a(phase_a_dir):
    phase_a_dir = Path(phase_a_dir)
    wl_ids, fam_of, Z = load_baseline_features(phase_a_dir / "baseline_features_raw.csv")
    tg = Targets(phase_a_dir / "target_runs_raw.csv")
    if tg.wl_ids != wl_ids:
        raise ValueError("Phase A: workload sets of features and targets differ")
    if any(tg.group[w] != fam_of[w] for w in wl_ids):
        raise ValueError("Phase A: family labels of features and targets differ")
    counts = {f: sum(fam_of[w] == f for w in wl_ids) for f in FAMILIES_4}
    if len(wl_ids) != 48 or any(v != 12 for v in counts.values()):
        raise ValueError(f"Phase A must be 4 families x 12 workloads, got {counts}")
    if set(tg.variants) != set(TRAIN_24_NAMES):
        raise ValueError("Phase A target runs must contain exactly the 24 training designs "
                         f"(found {tg.variants}); held-out designs must not exist before freezing")
    tg.require_designs(wl_ids, TRAIN_24_NAMES)
    return wl_ids, fam_of, Z, tg


def phase_a_arrays(wl_all, Z_all, tg, wl_ids):
    row = {w: i for i, w in enumerate(wl_all)}
    Z = np.array([Z_all[row[w]] for w in wl_ids])
    Y23 = np.array([[tg.y(w, c) for c in NON_NONE_TRAIN_23] for w in wl_ids])
    return Z, Y23


def cmd_train(args):
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    wl_all, fam_of, Z_all, tg = load_phase_a(args.phase_a_dir)

    summary_models, shas = {}, {}
    for name in MODEL_NAMES:
        t0 = time.time()
        excluded = None if name == "full48" else name[len("locto_"):]
        wl_ids = [w for w in wl_all if fam_of[w] != excluded]     # excluded family dropped here
        Z, Y23 = phase_a_arrays(wl_all, Z_all, tg, wl_ids)
        payload, cv_tables = build_frozen_payload(
            name, excluded, wl_ids, [fam_of[w] for w in wl_ids], Z, Y23)
        shas[name] = write_frozen(out_dir / f"frozen_stage2_{name}.json", payload)
        strip = lambda m: {k: m[k] for k in  # noqa: E731
                           ("model_type", "hyperparams", "cv_score", "cv_rmse_locto", "cv_rmse_lowo")}
        summary_models[name] = {
            "payload_sha256": shas[name], "excluded_family": excluded,
            "n_train_workloads": len(wl_ids),
            "selected_primary_15": strip(payload["selected_primary_15"]),
            "best_linear_15": strip(payload["best_linear_15"]),
            "selected_sensitivity_18": strip(payload["selected_sensitivity_18"]),
            "baseline_b_design": payload["baselines"]["b"]["design"],
            "baseline_c_tree": payload["baselines"]["c"]["tree"],
            **cv_tables,
        }
        print(f"[train] {name}: N={len(wl_ids)} primary={_model_desc(payload['selected_primary_15'])} "
              f"cv_score={payload['selected_primary_15']['cv_score']:.6f} "
              f"sha256={shas[name][:16]}... ({time.time() - t0:.1f}s)", flush=True)

    # Post-freeze evaluation of each LOCTO model on its excluded family (Phase A, 24 designs),
    # using the frozen files exactly as written (reloaded + hash-verified).
    frozen = {n: load_frozen(out_dir / f"frozen_stage2_{n}.json") for n in MODEL_NAMES}
    row = {w: i for i, w in enumerate(wl_all)}
    wl_eval, bundles = [], []
    for fam in FAMILIES_4:
        wls = [w for w in wl_all if fam_of[w] == fam]
        _require(not set(wls) & set(frozen[f"locto_{fam}"]["train_wl_ids"]), "LOCTO leak")
        wl_eval += wls
        bundles.append(predict_bundle(frozen[f"locto_{fam}"], Z_all[[row[w] for w in wls]]))
    bundle = concat_bundles(bundles)
    Yact, Y1, Y2 = build_y(wl_eval, [(tg, TRAIN_24_NAMES)])
    spec = dict(y_sets={"train_23": NON_NONE_TRAIN_23},
                edge_sets={"within_train_46": EDGES_TRAIN_46},
                regret_sets={"c24": (TRAIN_24_NAMES, TRAIN_24_NAMES, True)})
    pooled, _ = compute_metrics(wl_eval, Yact, bundle, split=(Y1, Y2), **spec)
    per_family = {}
    for fam in FAMILIES_4:
        rows = [i for i, w in enumerate(wl_eval) if fam_of[w] == fam]
        per_family[fam], _ = compute_metrics([wl_eval[i] for i in rows], Yact[rows],
                                             subset_bundle(bundle, rows),
                                             split=(Y1[rows], Y2[rows]), **spec)

    summary = {
        "format_version": FORMAT_VERSION,
        "selection_rule": frozen["full48"]["selection_rule"],
        "bootstrap": {"n_boot": N_BOOT, "seed": BOOT_SEED, "unit": "workload (paired block)"},
        "models": summary_models,
        "locto_phase_a_24designs": {"pooled_48": pooled, "per_excluded_family": per_family},
    }
    (out_dir / "cv_model_selection_summary.json").write_text(
        json.dumps(nan_to_none(to_builtin(summary)), sort_keys=True, indent=1) + "\n")

    lin = frozen["full48"]["best_linear_15"]
    beta = np.asarray(lin["beta"])
    tsv = [f"# full48 best_linear_15: {_model_desc(lin)}; cv_score={lin['cv_score']:.6f}",
           "# y_hat(W, c) = sum over active basis terms m of (theta0[m] + sum_j weight[m][j] * z~_j(W));",
           "# z~_j = clip((z_j - scaler_mean_j) / scaler_std_j, -4, +4): weights are per +1 training SD.",
           "\t".join(["basis_term", "theta0"] + FEAT_13)]
    for m, term in enumerate(lin["basis_names"]):
        tsv.append("\t".join([term, f"{lin['theta0'][m]:.8g}"] + [f"{b:.8g}" for b in beta[:, m]]))
    (out_dir / "linear_coefficients_full48.tsv").write_text("\n".join(tsv) + "\n")

    L = ["# Stage 2 model selection and LOCTO check on Phase A (24 training designs)", "",
         "Each `frozen_stage2_locto_<family>.json` (selected, standardized and fitted without the",
         "excluded family) is evaluated on its excluded family's 12 workloads x 24 Phase A designs",
         "(46 within-training single-bit Delta edges per workload). Regret uses the C_24 candidate",
         "set and C_24 oracle. CIs: paired workload block bootstrap, "
         f"{N_BOOT} resamples, seed {BOOT_SEED}.",
         "Split-rep regret: oracle design picked on repetition 1, all outcomes taken from the",
         "remaining repetitions (may be negative). This is an execution-record based check.", "",
         "## Frozen models", ""]
    L += md_table(["model", "N", "selected_primary_15", "cv_score", "rmse_locto", "rmse_lowo",
                   "best_linear_15", "selected_sensitivity_18", "(b)", "payload_sha256"],
                  [[n, s["n_train_workloads"], _model_desc(s["selected_primary_15"]),
                    _f(s["selected_primary_15"]["cv_score"], 5),
                    _f(s["selected_primary_15"]["cv_rmse_locto"], 5),
                    _f(s["selected_primary_15"]["cv_rmse_lowo"], 5),
                    _model_desc(s["best_linear_15"]), _model_desc(s["selected_sensitivity_18"]),
                    s["baseline_b_design"], f"`{s['payload_sha256']}`"]
                   for n, s in summary_models.items()])
    for n, s in summary_models.items():
        L += [f"Baseline (c) tree of `{n}`:", "", "```"] + tree_text(s["baseline_c_tree"]) + ["```", ""]
    L += render_metrics_md("Pooled LOCTO, 4 excluded families", pooled, "##")
    for fam in FAMILIES_4:
        L += render_metrics_md(f"Excluded family `{fam}`", per_family[fam], "##")
    (out_dir / "locto_phase_a_24designs_summary.md").write_text("\n".join(L))

    d, y = pooled["delta"]["within_train_46"]["overall"], pooled["y"]["train_23"]["overall"]
    print(f"[train] LOCTO Phase A (48 wl x 24 designs): Delta-RMSE model={d['rmse']['model']:.4f} "
          f"(d)={d['rmse']['d']:.4f} reduction={d['model_vs_d']['reduction_pct']:.2f}% | "
          f"y-RMSE model={y['rmse']['model']:.4f} (d)={y['rmse']['d']:.4f} "
          f"reduction={y['model_vs_d']['reduction_pct']:.2f}%")
    print(f"[train] wrote 5 frozen models + summaries to {out_dir}")


# --------------------------------------------------------------------------------------
# 9. predict
# --------------------------------------------------------------------------------------
def cmd_predict(args):
    payload = load_frozen(args.model_json)
    wl_ids, _, Z = load_baseline_features(args.features_csv)      # the only data file opened
    yhat = predict_from_params(payload[args.model_key], Z, ALL32)
    out_csv = Path(args.out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["wl_id", "variant", "y_pred", "selected_best"])
        for i, wl in enumerate(wl_ids):
            best = argmax_lex(ALL32, yhat[i])
            for j, c in enumerate(ALL32):
                w.writerow([wl, c, repr(float(yhat[i, j])), best])
    print(f"[predict] {payload['model_name']}/{args.model_key}: {len(wl_ids)} workloads x 32 "
          f"designs -> {out_csv}")


# --------------------------------------------------------------------------------------
# 10. evaluate (no retraining)
# --------------------------------------------------------------------------------------
def real_benchmark_map(wl_ids, group):
    """wl_id -> 'tpcc' | 'bomb' from the CSV label, else from workloads/stage2_holdout_real_12.csv."""
    fallback = {}
    ref = REPO_ROOT / "workloads" / "stage2_holdout_real_12.csv"
    if ref.is_file():
        fallback = {r["wl_id"]: r["benchmark"] for r in _read_rows(ref)}
    out = {}
    for w in wl_ids:
        for label in (group.get(w, ""), fallback.get(w, "")):
            s = label.lower().replace("-", "").replace("_", "")
            if "tpcc" in s or "bomb" in s:
                out[w] = "tpcc" if "tpcc" in s else "bomb"
                break
        else:
            raise ValueError(f"cannot tell whether {w} is TPC-C or BoMB")
    return out


def ab_drift(wl_ids, fam_of, tg_a, tg_b):
    d = np.array([abs(tg_b.y(w, "AB") - tg_a.y(w, "AB")) for w in wl_ids])
    out = {"n": len(wl_ids), "mean_abs": float(d.mean()), "max_abs": float(d.max()),
           "by_family": {}}
    for fam in sorted({fam_of[w] for w in wl_ids}, key=FAMILIES_4.index):
        sel = np.array([fam_of[w] == fam for w in wl_ids])
        out["by_family"][fam] = {"mean_abs": float(d[sel].mean()), "max_abs": float(d[sel].max())}
    return out


def bomb_l1_diagnostics(tg, bomb_wls):
    if not any(k[0] in bomb_wls for k in tg.l1):
        return {"available": False}
    per_design = {}
    for c in ALL32:
        vals = [v for w in bomb_wls for v in tg.l1.get((w, c), [])]
        if vals:
            per_design[c] = {"n_runs": len(vals), "mean_l1_commits": float(np.mean(vals)),
                             "min_l1_commits": int(min(vals)),
                             "zero_rate": float(np.mean([v == 0 for v in vals]))}
    return {"available": True, "none_l1_all_positive": per_design.get("none", {}).get(
        "min_l1_commits", 0) > 0, "per_design": per_design}


def grouped_metrics(wl_ids, groups, Yact, bundle, split, spec):
    out = {}
    for g in sorted(set(groups), key=groups.index):
        rows = [i for i, x in enumerate(groups) if x == g]
        out[g], _ = compute_metrics([wl_ids[i] for i in rows], Yact[rows],
                                    subset_bundle(bundle, rows),
                                    split=(split[0][rows], split[1][rows]), **spec)
    return out


def prereg_criteria(M, edge_key, y_key, reduction_min, strict_positive):
    """Mechanical readout of docs/stage2_protocol.md §5.3 (the final judgement stays with humans)."""
    d = M["delta"][edge_key]["overall"]["model_vs_d"]
    y = M["y"][y_key]["overall"]["model_vs_d"]
    reg = {m: v["mean"] for m, v in M["regret"]["c32"]["methods"].items()}
    meets = (lambda r: r > 0.0) if strict_positive else (lambda r: r >= reduction_min)
    out = {
        "delta_rmse_reduction_pct": d["reduction_pct"],
        "delta_rmse_diff_ci95_upper_below_0": d["rmse_diff_ci95"][1] < 0,
        "delta_meets_reduction_threshold": meets(d["reduction_pct"]),
        "y_rmse_reduction_pct": y["reduction_pct"],
        "y_rmse_diff_ci95_upper_below_0": y["rmse_diff_ci95"][1] < 0,
        "y_meets_reduction_threshold": meets(y["reduction_pct"]),
        "reduction_threshold": "> 0% (target >= 10%)" if strict_positive else f">= {reduction_min}%",
        "mean_regret_pct_c32": reg,
        "mean_regret_below_a_b_d": all(reg["model"] < reg[m] for m in ("a", "b", "d")),
        "mean_regret_le_c": reg["model"] <= reg["c"],
    }
    out["accuracy_criterion"] = all(out[k] for k in (
        "delta_rmse_diff_ci95_upper_below_0", "delta_meets_reduction_threshold",
        "y_rmse_diff_ci95_upper_below_0", "y_meets_reduction_threshold"))
    out["selection_criterion"] = out["mean_regret_below_a_b_d"] and out["mean_regret_le_c"]
    return out


def cmd_evaluate(args):
    frozen_dir, pa, pb = Path(args.frozen_dir), Path(args.phase_a_dir), Path(args.phase_b_dir)
    out_dir = Path(args.out_dir)
    # 1) Integrity first: all 5 frozen models must verify before any data is evaluated.
    frozen = {n: load_frozen(frozen_dir / f"frozen_stage2_{n}.json") for n in MODEL_NAMES}
    for n in MODEL_NAMES:
        _require(frozen[n]["model_name"] == n, f"{n}: model_name mismatch")
    out_dir.mkdir(parents=True, exist_ok=True)
    full = frozen["full48"]

    wl_a, fam_of, Z_a, tg_a = load_phase_a(pa)
    row_a = {w: i for i, w in enumerate(wl_a)}
    data_match = {}
    for n in MODEL_NAMES:
        wls = frozen[n]["train_wl_ids"]
        data_match[n] = (set(wls) <= set(wl_a) and frozen[n]["train_data_sha256"]
                         == train_data_sha256(wls, *phase_a_arrays(wl_a, Z_a, tg_a, wls)))
        if not data_match[n]:
            raise ValueError(f"Phase A data in {pa} differs from frozen train_data_sha256 of {n}")

    tg_bt = Targets(pb / "synth_train_holdout_target_runs_raw.csv")
    if set(tg_bt.wl_ids) != set(wl_a):
        raise ValueError("Phase B synth_train_holdout workloads differ from Phase A workloads")
    tg_bt.require_designs(wl_a, ["none", "AB"] + HOLDOUT_8_NAMES)
    wl_v, grp_v, Z_v = load_baseline_features(pb / "synth_val_baseline_features_raw.csv")
    tg_v = Targets(pb / "synth_val_target_runs_raw.csv")
    wl_r, grp_r, Z_r = load_baseline_features(pb / "holdout_real_baseline_features_raw.csv")
    tg_r = Targets(pb / "holdout_real_target_runs_raw.csv")
    for label, wls, tg, n_expect in (("synth_val", wl_v, tg_v, 16), ("holdout_real", wl_r, tg_r, 12)):
        if tg.wl_ids != wls or len(wls) != n_expect:
            raise ValueError(f"Phase B {label}: expected {n_expect} workloads with both "
                             f"features and targets (features {len(wls)}, targets {len(tg.wl_ids)})")
        if set(wls) & set(full["train_wl_ids"]):
            raise ValueError(f"Phase B {label}: overlaps the training workloads")
        tg.require_designs(wls, ALL32)      # all 32 designs x exact repetitions {1, 2, 3}
    bench = real_benchmark_map(wl_r, {**tg_r.group, **{w: g for w, g in grp_r.items() if g}})
    if list(bench.values()).count("tpcc") != 8 or list(bench.values()).count("bomb") != 4:
        raise ValueError("holdout_real must be 8 TPC-C + 4 BoMB workloads")

    spec32 = dict(
        y_sets={"all_31": [c for c in ALL32 if c != "none"], "train_23": NON_NONE_TRAIN_23,
                "holdout_8": HOLDOUT_8_NAMES},
        edge_sets={"all_80": EDGES_80, "within_train_46": EDGES_TRAIN_46,
                   "within_holdout_6": EDGES_HOLDOUT_6, "cross_28": EDGES_CROSS_28},
        regret_sets={"c32": (ALL32, ALL32, True),
                     "c24_aux": (TRAIN_24_NAMES, TRAIN_24_NAMES, True)})
    results, cells, selections = {}, [], []

    def record(block, wl_ids, groups, Yact, bundle, sel_rows):
        grp = dict(zip(wl_ids, groups))
        for i, w in enumerate(wl_ids):
            for j, c in enumerate(ALL32):
                if math.isfinite(Yact[i, j]):
                    cells.append([block, w, grp[w], c, repr(float(Yact[i, j]))] + [
                        repr(float(bundle["pred"][m][i, j])) for m in PRED_METHODS[1:]])
        for r in sel_rows:
            selections.append([block, r["wl_id"], grp[r["wl_id"]], r["regret_set"], r["method"],
                               r["chosen"], repr(r["regret_pct"])])

    # ---- Primary I: synth_val_16 (full48, 32 designs, same-node Phase B) ----
    Y, Y1, Y2 = build_y(wl_v, [(tg_v, ALL32)])
    bundle = predict_bundle(full, Z_v)
    groups = [grp_v[w] for w in wl_v]
    M, sel = compute_metrics(wl_v, Y, bundle, split=(Y1, Y2), **spec32)
    record("primary_I_synth_val_16", wl_v, groups, Y, bundle, sel)
    results["primary_I_synth_val_16"] = {
        "frozen_model": "full48", "overall": M,
        "by_family": grouped_metrics(wl_v, groups, Y, bundle, (Y1, Y2), spec32),
        "prereg_criteria": prereg_criteria(M, "all_80", "all_31", 15.0, False)}

    # ---- Primary II: LOCTO (locto_<fam> on its excluded family; Phase A 24 + Phase B 8) ----
    combined = [(tg_a, TRAIN_24_NAMES), (tg_bt, HOLDOUT_8_NAMES)]
    wl_l, bundles = [], []
    for fam in FAMILIES_4:
        model = frozen[f"locto_{fam}"]
        wls = [w for w in wl_a if fam_of[w] == fam]
        if model["excluded_family"] != fam or set(wls) & set(model["train_wl_ids"]):
            raise ValueError(f"locto_{fam}: excluded-family workloads appear in its training set")
        wl_l += wls
        bundles.append(predict_bundle(model, Z_a[[row_a[w] for w in wls]]))
    bundle = concat_bundles(bundles)
    Y, Y1, Y2 = build_y(wl_l, combined)
    groups = [fam_of[w] for w in wl_l]
    spec_locto = dict(
        y_sets={"all_31": spec32["y_sets"]["all_31"], "phase_a_train_23": NON_NONE_TRAIN_23,
                "phase_b_holdout_8": HOLDOUT_8_NAMES},
        edge_sets={"all_80": EDGES_80, "within_phase_a_46": EDGES_TRAIN_46,
                   "within_phase_b_6_axis3": EDGES_HOLDOUT_6, "cross_phase_28": EDGES_CROSS_28},
        regret_sets=spec32["regret_sets"])
    M, sel = compute_metrics(wl_l, Y, bundle, split=(Y1, Y2), **spec_locto)
    record("primary_II_locto_48", wl_l, groups, Y, bundle, sel)
    results["primary_II_locto_48"] = {
        "frozen_model": "locto_<excluded_family> (one per fold)", "overall": M,
        "by_family": grouped_metrics(wl_l, groups, Y, bundle, (Y1, Y2), spec_locto),
        "ab_drift": ab_drift(wl_l, fam_of, tg_a, tg_bt),
        "prereg_criteria": prereg_criteria(M, "all_80", "all_31", 15.0, False)}

    # ---- Primary III: holdout_real_12 (full48, zero-shot TPC-C + BoMB) ----
    Y, Y1, Y2 = build_y(wl_r, [(tg_r, ALL32)])
    bundle = predict_bundle(full, Z_r)
    groups = [bench[w] for w in wl_r]
    M, sel = compute_metrics(wl_r, Y, bundle, split=(Y1, Y2), **spec32)
    record("primary_III_holdout_real_12", wl_r, groups, Y, bundle, sel)
    results["primary_III_holdout_real_12"] = {
        "frozen_model": "full48", "overall": M,
        "by_benchmark": grouped_metrics(wl_r, groups, Y, bundle, (Y1, Y2), spec32),
        "bomb_l1_diagnostics": bomb_l1_diagnostics(tg_r, [w for w in wl_r if bench[w] == "bomb"]),
        "prereg_criteria": prereg_criteria(M, "all_80", "all_31", 10.0, True)}

    # ---- Axis 2: unseen 8 designs on the 48 training workloads (full48) ----
    Y, Y1, Y2 = build_y(wl_a, combined)
    bundle = predict_bundle(full, Z_a)
    groups = [fam_of[w] for w in wl_a]
    spec_axis2 = dict(
        y_sets={"phase_b_holdout_8": HOLDOUT_8_NAMES},
        edge_sets={"within_phase_b_6": EDGES_HOLDOUT_6, "cross_phase_28": EDGES_CROSS_28},
        regret_sets={"c8": (HOLDOUT_8_NAMES, HOLDOUT_8_NAMES, False),
                     "c8_plus_none_oracle": (HOLDOUT_8_NAMES, HOLDOUT_8_NAMES + ["none"], False)})
    M, sel = compute_metrics(wl_a, Y, bundle, split=(Y1, Y2), **spec_axis2)
    record("axis2_synth_train_48_holdout_designs", wl_a, groups, Y, bundle, sel)
    results["axis2_synth_train_48_holdout_designs"] = {
        "frozen_model": "full48", "overall": M,
        "by_family": grouped_metrics(wl_a, groups, Y, bundle, (Y1, Y2), spec_axis2),
        "ab_drift": ab_drift(wl_a, fam_of, tg_a, tg_bt)}

    notes = [
        "All numbers come from frozen models (payload_sha256 verified); nothing is refitted.",
        "Predictor inputs are instrumented-none features only; y(W, c) is normalized by the "
        "same-phase, same-node non-instrumented none.",
        "(a) predicts 0 and selects none; (b), (c) select within C_24; model and (d) select by "
        "arg-max of y_hat within the candidate set (exact ties: lexicographically smallest code).",
        "Axis 2 regret `c8`: oracle = best of the 8 held-out designs; (a) is the none reference "
        "(y = 0), so its regret is negative when every held-out design is slower than none. "
        "`c8_plus_none_oracle` adds none to the oracle set (all regrets >= 0).",
        "Split-rep regret: oracle design picked on repetition 1, outcomes of the oracle and of "
        "every method taken from the remaining repetitions (may be negative).",
        f"Collapse cells: y < {COLLAPSE_Y}; a Delta edge is a collapse edge if either endpoint is.",
        f"CIs: paired workload block bootstrap, {N_BOOT} resamples, seed {BOOT_SEED}, percentile.",
        "model18 / (d) [18] are the pre-specified 18-basis sensitivity analysis (secondary).",
        "Execution-record based evaluation; not a mathematical guarantee.",
    ]
    summary = {
        "format_version": FORMAT_VERSION,
        "frozen_models": {n: {"payload_sha256": payload_sha256(frozen[n]),
                              "selected_primary_15": _model_desc(frozen[n]["selected_primary_15"]),
                              "phase_a_data_matches_frozen_training_data": data_match[n]}
                          for n in MODEL_NAMES},
        "bootstrap": {"n_boot": N_BOOT, "seed": BOOT_SEED, "unit": "workload (paired block)"},
        "notes": notes,
        "results": results,
    }
    (out_dir / "stage2_evaluation_summary.json").write_text(
        json.dumps(nan_to_none(to_builtin(summary)), sort_keys=True, indent=1) + "\n")
    with (out_dir / "stage2_evaluation_cells.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["block", "wl_id", "group", "variant", "y_actual"]
                   + [f"y_pred_{m}" for m in PRED_METHODS[1:]])
        w.writerows(cells)
    with (out_dir / "stage2_evaluation_selection.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["block", "wl_id", "group", "regret_set", "method", "chosen", "regret_pct"])
        w.writerows(selections)

    L = ["# Stage 2 frozen-model evaluation (zero retraining)", ""] + [f"- {n}" for n in notes] + [""]
    L += ["## Frozen models", ""]
    L += md_table(["model", "selected_primary_15", "payload_sha256", "Phase A data matches"],
                  [[n, v["selected_primary_15"], f"`{v['payload_sha256']}`",
                    v["phase_a_data_matches_frozen_training_data"]]
                   for n, v in summary["frozen_models"].items()])
    L += ["## Pre-registered criteria readout (mechanical; C_32, all 80 edges, 31 designs)", ""]
    prim = [k for k in results if k.startswith("primary")]
    L += md_table(["block", "Delta-RMSE red. %", "Delta CI upper < 0", "y-RMSE red. %",
                   "y CI upper < 0", "threshold", "accuracy", "regret < (a),(b),(d)",
                   "regret <= (c)", "selection"],
                  [[k, _f(c["delta_rmse_reduction_pct"], 2), c["delta_rmse_diff_ci95_upper_below_0"],
                    _f(c["y_rmse_reduction_pct"], 2), c["y_rmse_diff_ci95_upper_below_0"],
                    c["reduction_threshold"], c["accuracy_criterion"], c["mean_regret_below_a_b_d"],
                    c["mean_regret_le_c"], c["selection_criterion"]]
                   for k in prim for c in [results[k]["prereg_criteria"]]])
    for k, res in results.items():
        L += [f"## {k} (frozen model: {res['frozen_model']})", ""]
        if "ab_drift" in res:
            dr = res["ab_drift"]
            L += [f"AB drift |y_B(AB) - y_A(AB)|: mean {_f(dr['mean_abs'])}, max {_f(dr['max_abs'])} "
                  f"(n = {dr['n']}); by family: " + ", ".join(
                      f"{fam} mean {_f(v['mean_abs'])} / max {_f(v['max_abs'])}"
                      for fam, v in dr["by_family"].items()), ""]
        L += render_metrics_md("Overall", res["overall"])
        for gkey in ("by_family", "by_benchmark"):
            if gkey in res:
                L += render_groups_md(gkey.replace("_", " ").capitalize(), res[gkey])
        l1 = res.get("bomb_l1_diagnostics")
        if l1 is not None:
            L += ["### BoMB L1 (UpdateProductCostMaster) commit diagnostics", ""]
            if not l1["available"]:
                L += ["`bomb_l1_commits` column not present: diagnostics not available.", ""]
            else:
                L += [f"none L1 commits all positive: {l1['none_l1_all_positive']}", ""]
                L += md_table(["design", "runs", "mean L1 commits", "min L1 commits", "zero rate"],
                              [[c, v["n_runs"], _f(v["mean_l1_commits"], 1), v["min_l1_commits"],
                                _f(v["zero_rate"], 3)] for c, v in l1["per_design"].items()])
    (out_dir / "stage2_evaluation_summary.md").write_text("\n".join(L))

    for k in prim:
        c = results[k]["prereg_criteria"]
        print(f"[evaluate] {k}: Delta-RMSE reduction {c['delta_rmse_reduction_pct']:.2f}% | "
              f"y-RMSE reduction {c['y_rmse_reduction_pct']:.2f}% | accuracy={c['accuracy_criterion']} "
              f"selection={c['selection_criterion']}")
    print(f"[evaluate] wrote summary (json/md) + cells/selection CSVs to {out_dir}")


# --------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("train", help="nested selection + freeze 5 models from Phase A")
    p.add_argument("--phase-a-dir", required=True)
    p.add_argument("--out-dir", required=True)
    p.set_defaults(func=cmd_train)
    p = sub.add_parser("predict", help="pure inference from baseline features only")
    p.add_argument("--model-json", required=True)
    p.add_argument("--features-csv", required=True)
    p.add_argument("--out-csv", required=True)
    p.add_argument("--model-key", default="selected_primary_15",
                   choices=["selected_primary_15", "best_linear_15", "selected_sensitivity_18"])
    p.set_defaults(func=cmd_predict)
    p = sub.add_parser("evaluate", help="evaluate the 5 frozen models on Phase B (no retraining)")
    p.add_argument("--frozen-dir", required=True)
    p.add_argument("--phase-a-dir", required=True)
    p.add_argument("--phase-b-dir", required=True)
    p.add_argument("--out-dir", required=True)
    p.set_defaults(func=cmd_evaluate)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
