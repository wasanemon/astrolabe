"""Step 14 predictor: workload features, modification basis, and four small models.

Target:  y(w, c) = ln TPS(w, c) - ln TPS(w, none)   for c = (A, B, C, D) in {0,1}^4.

Leak-prevention contract (the only inputs any model sees):
  1. workload settings        (hot_pos, max_ope, hot_num, hot_ronly_ratio, tuple_num)
  2. values measured on `none` of the SAME workload (variant == "none" rows only)
  3. the modification flags   phi(c) = [A, B, C, D, AB, AC, AD, BC, BD, CD]
Nothing measured on any non-`none` combination can reach a feature:
`build_workload_feature_dict` raises ValueError if it is handed such a row.

Every model predicts exactly 0.0 for c == none (phi(c) == 0).
Only numpy / scipy are used (no scikit-learn).

Common model interface (one row per (workload, combination) cell):
  fit(X, Phi, y, groups)   X: (n, p) raw workload features, Phi: (n, 10),
                           y: (n,), groups: (n,) workload ids (for inner CV splits)
  predict(X, Phi) -> (n,)
  to_dict() / from_dict()  JSON-serialisable round trip
"""

from __future__ import annotations

import math

import numpy as np
from scipy.spatial.distance import cdist

# --------------------------------------------------------------------------
# Workload features x(w)
# --------------------------------------------------------------------------

CONFIG_KEYS = ("hot_pos", "max_ope", "hot_num", "hot_ronly_ratio", "tuple_num")

FEATURE_NAMES = (
    # (1) workload settings
    "u_pos",                        # hot_idx / max(1, K-1): head 0, mid (K//2)/(K-1), tail 1
    "hot_before_early_validation",  # 1 if hot_idx < K//2 (D fires after the hot access), else 0
    "log2_max_ope",
    "log2_hot_num",
    "hot_ronly_frac",               # R / 100
    "log10_tuple_num",
    # (2) measured on `none` of this workload only (mean over its repetitions)
    "none_mean_ln_tps",
    "none_abort_rate",
    "none_ln_attempts_per_commit",  # ln(1 / max(1 - abort_rate, 1e-4))
    "none_hot_write_abort_rate",
    "none_hot_read_abort_rate",     # "NA" (no hot reads, ronly == 0) -> 0.0
    "none_ln_first_attempt_ns",     # ln t1
    "none_ln_retry_attempt_ns",     # ln max(t_r, 1)
    "none_ln_cache_speedup",        # ln(t1 / max(t_r, 1))  (= difference of the two above)
)

PHI_NAMES = ("A", "B", "C", "D", "AB", "AC", "AD", "BC", "BD", "CD")


def hot_index(hot_pos: str, max_ope: int) -> int:
    """0-based position of the hot-row access inside a transaction of max_ope operations."""
    if hot_pos == "head":
        return 0
    if hot_pos == "mid":
        return max_ope // 2
    if hot_pos == "tail":
        return max_ope - 1
    raise ValueError(f"unknown hot_pos: {hot_pos!r}")


def _float_or(value: str, na_default: float | None, what: str) -> float:
    if value == "NA":
        if na_default is None:
            raise ValueError(f"{what} is NA in a none run")
        return na_default
    return float(value)


def build_workload_feature_dict(wl_row: dict, none_runs: list[dict]) -> dict[str, float]:
    """Features of one workload from its settings and its `none` runs ONLY.

    wl_row    : dict with CONFIG_KEYS (and optionally wl_id).
    none_runs : run rows of this workload with variant == "none" (>= 1 row).
    Raises ValueError if any row is not a `none` run or belongs to another workload.
    """
    if not none_runs:
        raise ValueError("none_runs is empty: features need at least one none run")
    for r in none_runs:
        if r["variant"] != "none":
            raise ValueError(
                f"feature leak: variant {r['variant']!r} passed to build_workload_feature_dict "
                "(only variant == 'none' rows are allowed)"
            )
        if "wl_id" in wl_row and r["wl_id"] != wl_row["wl_id"]:
            raise ValueError(f"none run of {r['wl_id']} passed for workload {wl_row['wl_id']}")
        for k in CONFIG_KEYS:
            if str(r[k]) != str(wl_row[k]):
                raise ValueError(f"none run setting {k}={r[k]} != workload setting {wl_row[k]}")

    K = int(wl_row["max_ope"])
    idx = hot_index(wl_row["hot_pos"], K)

    def mean(col: str, na_default: float | None = None) -> float:
        return float(np.mean([_float_or(r[col], na_default, col) for r in none_runs]))

    abort_rate = mean("abort_rate")
    t1 = mean("first_attempt_avg_ns")
    tr = max(mean("retry_attempt_avg_ns"), 1.0)
    return {
        "u_pos": idx / max(1, K - 1),
        "hot_before_early_validation": 1.0 if idx < K // 2 else 0.0,
        "log2_max_ope": math.log2(K),
        "log2_hot_num": math.log2(int(wl_row["hot_num"])),
        "hot_ronly_frac": float(wl_row["hot_ronly_ratio"]) / 100.0,
        "log10_tuple_num": math.log10(int(wl_row["tuple_num"])),
        "none_mean_ln_tps": float(np.mean([math.log(float(r["tps"])) for r in none_runs])),
        "none_abort_rate": abort_rate,
        "none_ln_attempts_per_commit": math.log(1.0 / max(1.0 - abort_rate, 1e-4)),
        "none_hot_write_abort_rate": mean("hot_write_abort_rate"),
        "none_hot_read_abort_rate": mean("hot_read_abort_rate", na_default=0.0),
        "none_ln_first_attempt_ns": math.log(t1),
        "none_ln_retry_attempt_ns": math.log(tr),
        "none_ln_cache_speedup": math.log(t1 / tr),
    }


def feature_vector(feature_dict: dict[str, float]) -> np.ndarray:
    return np.array([feature_dict[k] for k in FEATURE_NAMES], dtype=float)


def phi(flags: tuple[int, int, int, int]) -> np.ndarray:
    """Modification basis [A, B, C, D, AB, AC, AD, BC, BD, CD]; all zeros for none."""
    a, b, c, d = (float(v) for v in flags)
    return np.array([a, b, c, d, a * b, a * c, a * d, b * c, b * d, c * d])


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------

def _fit_standardizer(X: np.ndarray, groups: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mean / std over the workloads present in (X, groups) -- one row per workload."""
    _, first = np.unique(groups, return_index=True)
    Xw = X[first]
    mean, std = Xw.mean(axis=0), Xw.std(axis=0)
    std[std < 1e-12] = 1.0  # constant feature inside this subset
    return mean, std


def _inner_fold_ids(groups: np.ndarray, k: int = 6) -> np.ndarray:
    """Deterministic workload-level folds: i-th workload (sorted by id) -> fold i % k."""
    uniq = np.unique(groups)
    fold_of = {g: i % min(k, len(uniq)) for i, g in enumerate(uniq)}
    return np.array([fold_of[g] for g in groups])


class _Model:
    name = ""

    def predict(self, X: np.ndarray, Phi: np.ndarray) -> np.ndarray:
        out = np.asarray(self._raw_predict(np.asarray(X, float), np.asarray(Phi, float)), float)
        out[~Phi.astype(bool).any(axis=1)] = 0.0  # c == none is exactly 0.0 by definition
        return out


# --------------------------------------------------------------------------
# (d) Workload-agnostic baseline: ridge on phi(c) only
# --------------------------------------------------------------------------

class WorkloadAgnosticModel(_Model):
    name = "workload_agnostic"
    LAMBDA = 1e-6

    def fit(self, X, Phi, y, groups):
        self.beta = np.linalg.solve(Phi.T @ Phi + self.LAMBDA * np.eye(Phi.shape[1]), Phi.T @ y)
        self.selected = {"lambda": self.LAMBDA}
        return self

    def _raw_predict(self, X, Phi):
        return Phi @ self.beta

    def to_dict(self):
        return {"model_type": self.name, "selected": self.selected, "beta": self.beta.tolist()}

    @classmethod
    def from_dict(cls, d):
        m = cls()
        m.selected, m.beta = d["selected"], np.array(d["beta"])
        return m


# --------------------------------------------------------------------------
# 1. Ridge linear interaction model
# --------------------------------------------------------------------------

class RidgeInteractionModel(_Model):
    """y ~ sum_j phi_j(c) * (b_j0 + b_j . x~(w)); L2 penalty on b_j (not on b_j0).

    The 10 workload-independent coefficients b_j0 are left unpenalised (they play the
    role of intercepts), so lambda -> infinity recovers the workload-agnostic model (d).
    """

    name = "ridge_interaction"
    LAMBDAS = (0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0)

    @staticmethod
    def _design(Xs, Phi):
        Z = np.hstack([np.ones((len(Xs), 1)), Xs])                       # (n, 1+p)
        return (Phi[:, :, None] * Z[:, None, :]).reshape(len(Xs), -1)    # (n, 10*(1+p))

    @staticmethod
    def _solve(D, y, lam, p):
        pen = np.full(D.shape[1], lam)
        pen[:: p + 1] = 0.0  # columns phi_j * 1
        return np.linalg.solve(D.T @ D + np.diag(pen), D.T @ y)

    def fit(self, X, Phi, y, groups):
        p = X.shape[1]
        folds = _inner_fold_ids(groups)
        sse = np.zeros(len(self.LAMBDAS))
        for f in np.unique(folds):
            tr, va = folds != f, folds == f
            mean, std = _fit_standardizer(X[tr], groups[tr])
            Dtr = self._design((X[tr] - mean) / std, Phi[tr])
            Dva = self._design((X[va] - mean) / std, Phi[va])
            for i, lam in enumerate(self.LAMBDAS):
                sse[i] += np.sum((Dva @ self._solve(Dtr, y[tr], lam, p) - y[va]) ** 2)
        lam = self.LAMBDAS[int(np.argmin(sse))]
        self.selected = {"lambda": lam}
        self.inner_cv_rmse = {str(l): float(np.sqrt(s / len(y))) for l, s in zip(self.LAMBDAS, sse)}
        self.mean, self.std = _fit_standardizer(X, groups)
        self.beta = self._solve(self._design((X - self.mean) / self.std, Phi), y, lam, p)
        return self

    def _raw_predict(self, X, Phi):
        return self._design((X - self.mean) / self.std, Phi) @ self.beta

    def to_dict(self):
        return {
            "model_type": self.name, "selected": self.selected, "inner_cv_rmse": self.inner_cv_rmse,
            "mean": self.mean.tolist(), "std": self.std.tolist(), "beta": self.beta.tolist(),
        }

    @classmethod
    def from_dict(cls, d):
        m = cls()
        m.selected, m.inner_cv_rmse = d["selected"], d["inner_cv_rmse"]
        m.mean, m.std, m.beta = np.array(d["mean"]), np.array(d["std"]), np.array(d["beta"])
        return m


# --------------------------------------------------------------------------
# 2. RBF kernel ridge model
# --------------------------------------------------------------------------

class RbfKernelRidgeModel(_Model):
    """Kernel ridge with K((w,c),(w',c')) = (1 + exp(-gamma |x~(w)-x~(w')|^2)) * phi(c).phi(c')."""

    name = "rbf_kernel_ridge"
    GAMMAS = (0.003, 0.01, 0.03, 0.1, 0.3)
    LAMBDAS = (0.001, 0.01, 0.1, 1.0)

    @staticmethod
    def _kernel(XsA, PhiA, XsB, PhiB, gamma):
        return (1.0 + np.exp(-gamma * cdist(XsA, XsB, "sqeuclidean"))) * (PhiA @ PhiB.T)

    @staticmethod
    def _solve(K, y, lam):
        return np.linalg.solve(K + lam * np.eye(len(y)), y)

    def fit(self, X, Phi, y, groups):
        folds = _inner_fold_ids(groups)
        grid = [(g, l) for g in self.GAMMAS for l in self.LAMBDAS]
        sse = dict.fromkeys(grid, 0.0)
        for f in np.unique(folds):
            tr, va = folds != f, folds == f
            mean, std = _fit_standardizer(X[tr], groups[tr])
            Xtr, Xva = (X[tr] - mean) / std, (X[va] - mean) / std
            for g in self.GAMMAS:
                Ktr = self._kernel(Xtr, Phi[tr], Xtr, Phi[tr], g)
                Kva = self._kernel(Xva, Phi[va], Xtr, Phi[tr], g)
                for l in self.LAMBDAS:
                    sse[(g, l)] += np.sum((Kva @ self._solve(Ktr, y[tr], l) - y[va]) ** 2)
        gamma, lam = min(grid, key=lambda gl: sse[gl])  # first minimum in grid order
        self.selected = {"gamma": gamma, "lambda": lam}
        self.inner_cv_rmse = {f"gamma={g},lambda={l}": float(np.sqrt(sse[(g, l)] / len(y))) for g, l in grid}
        self.mean, self.std = _fit_standardizer(X, groups)
        self.Xs_train, self.Phi_train = (X - self.mean) / self.std, Phi.copy()
        self.alpha = self._solve(self._kernel(self.Xs_train, Phi, self.Xs_train, Phi, gamma), y, lam)
        return self

    def _raw_predict(self, X, Phi):
        Xs = (X - self.mean) / self.std
        return self._kernel(Xs, Phi, self.Xs_train, self.Phi_train, self.selected["gamma"]) @ self.alpha

    def to_dict(self):
        return {
            "model_type": self.name, "selected": self.selected, "inner_cv_rmse": self.inner_cv_rmse,
            "mean": self.mean.tolist(), "std": self.std.tolist(),
            "Xs_train": self.Xs_train.tolist(), "Phi_train": self.Phi_train.tolist(),
            "alpha": self.alpha.tolist(),
        }

    @classmethod
    def from_dict(cls, d):
        m = cls()
        m.selected, m.inner_cv_rmse = d["selected"], d["inner_cv_rmse"]
        m.mean, m.std = np.array(d["mean"]), np.array(d["std"])
        m.Xs_train, m.Phi_train, m.alpha = np.array(d["Xs_train"]), np.array(d["Phi_train"]), np.array(d["alpha"])
        return m


# --------------------------------------------------------------------------
# 3. Small gradient-boosted regression trees (numpy only)
# --------------------------------------------------------------------------

class SmallGBRTModel(_Model):
    """Shallow squared-loss boosting on [x(w), phi(c)].

    Trees are invariant to monotone rescaling of a feature, so raw x(w) is used
    (no standardisation, hence no statistics to leak). Split candidates per feature
    are midpoints of its distinct training values, thinned to quantiles when there
    are more than MAX_THRESHOLDS. Depth and tree count are chosen by inner CV.
    """

    name = "small_gbrt"
    LEARNING_RATE = 0.08
    DEPTHS = (2, 3)
    N_TREES = (60, 120, 240)
    MAX_THRESHOLDS = 15
    MIN_LEAF = 5

    @staticmethod
    def _inputs(X, Phi):
        return np.hstack([X, Phi])

    @classmethod
    def _split_candidates(cls, F):
        feats, thrs = [], []
        for j in range(F.shape[1]):
            u = np.unique(F[:, j])
            t = (u[:-1] + u[1:]) / 2.0
            if len(t) > cls.MAX_THRESHOLDS:
                q = np.linspace(0.0, 1.0, cls.MAX_THRESHOLDS + 2)[1:-1]
                t = np.unique(np.quantile(F[:, j], q))
            feats += [j] * len(t)
            thrs += list(t)
        return np.array(feats, dtype=int), np.array(thrs, dtype=float)

    @classmethod
    def _grow(cls, L, r, idx, depth, feats, thrs):
        """L[i, t] = 1.0 if sample i goes left under candidate split t. Returns a nested dict."""
        m, total = len(idx), r[idx].sum()
        leaf = {"value": float(total / m)}
        if depth == 0 or m < 2 * cls.MIN_LEAF:
            return leaf
        Li = L[idx]
        nL, sL = Li.sum(axis=0), r[idx] @ Li
        nR, sR = m - nL, total - sL
        ok = (nL >= cls.MIN_LEAF) & (nR >= cls.MIN_LEAF)
        if not ok.any():
            return leaf
        gain = np.full(len(feats), -np.inf)
        gain[ok] = sL[ok] ** 2 / nL[ok] + sR[ok] ** 2 / nR[ok] - total ** 2 / m  # SSE reduction
        t = int(np.argmax(gain))
        if gain[t] <= 1e-12:
            return leaf
        go_left = Li[:, t] > 0.5
        return {
            "feat": int(feats[t]), "thr": float(thrs[t]),
            "left": cls._grow(L, r, idx[go_left], depth - 1, feats, thrs),
            "right": cls._grow(L, r, idx[~go_left], depth - 1, feats, thrs),
        }

    @classmethod
    def _tree_predict(cls, tree, F):
        if "value" in tree:
            return np.full(len(F), tree["value"])
        left = F[:, tree["feat"]] <= tree["thr"]
        out = np.empty(len(F))
        out[left] = cls._tree_predict(tree["left"], F[left])
        out[~left] = cls._tree_predict(tree["right"], F[~left])
        return out

    @classmethod
    def _boost(cls, F, y, depth, n_trees):
        feats, thrs = cls._split_candidates(F)
        L = (F[:, feats] <= thrs).astype(float)
        f0 = float(y.mean())
        pred, trees, all_idx = np.full(len(y), f0), [], np.arange(len(y))
        for _ in range(n_trees):
            tree = cls._grow(L, y - pred, all_idx, depth, feats, thrs)
            pred += cls.LEARNING_RATE * cls._tree_predict(tree, F)
            trees.append(tree)
        return f0, trees

    def fit(self, X, Phi, y, groups):
        F = self._inputs(X, Phi)
        folds = _inner_fold_ids(groups)
        grid = [(d, n) for d in self.DEPTHS for n in self.N_TREES]
        sse = dict.fromkeys(grid, 0.0)
        for f in np.unique(folds):
            tr, va = folds != f, folds == f
            for d in self.DEPTHS:
                f0, trees = self._boost(F[tr], y[tr], d, max(self.N_TREES))
                pred = np.full(int(va.sum()), f0)
                for n, tree in enumerate(trees, start=1):  # staged predictions: one fit covers all N_TREES
                    pred += self.LEARNING_RATE * self._tree_predict(tree, F[va])
                    if n in self.N_TREES:
                        sse[(d, n)] += np.sum((pred - y[va]) ** 2)
        depth, n_trees = min(grid, key=lambda dn: sse[dn])  # first minimum in grid order
        self.selected = {"depth": depth, "n_trees": n_trees, "learning_rate": self.LEARNING_RATE}
        self.inner_cv_rmse = {f"depth={d},n_trees={n}": float(np.sqrt(sse[(d, n)] / len(y))) for d, n in grid}
        self.f0, self.trees = self._boost(F, y, depth, n_trees)
        return self

    def _raw_predict(self, X, Phi):
        F = self._inputs(X, Phi)
        pred = np.full(len(F), self.f0)
        for tree in self.trees:
            pred += self.LEARNING_RATE * self._tree_predict(tree, F)
        return pred

    def to_dict(self):
        return {
            "model_type": self.name, "selected": self.selected, "inner_cv_rmse": self.inner_cv_rmse,
            "f0": self.f0, "trees": self.trees,
        }

    @classmethod
    def from_dict(cls, d):
        m = cls()
        m.selected, m.inner_cv_rmse, m.f0, m.trees = d["selected"], d["inner_cv_rmse"], d["f0"], d["trees"]
        return m


# --------------------------------------------------------------------------

CANDIDATE_MODELS = (RidgeInteractionModel, RbfKernelRidgeModel, SmallGBRTModel)
MODEL_CLASSES = {cls.name: cls for cls in CANDIDATE_MODELS + (WorkloadAgnosticModel,)}


def model_from_dict(d: dict) -> _Model:
    return MODEL_CLASSES[d["model_type"]].from_dict(d)
