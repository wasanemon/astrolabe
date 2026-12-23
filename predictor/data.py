"""Run-CSV loading and cell aggregation shared by train_step14.py and evaluate_step16.py."""

from __future__ import annotations

import csv
import hashlib
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

from models import CONFIG_KEYS, build_workload_feature_dict, feature_vector, phi

# name -> (A, B, C, D); canonical order (none first, so argmax ties resolve to the simpler combo)
COMBOS_16 = {
    "none": (0, 0, 0, 0),
    "A": (1, 0, 0, 0), "B": (0, 1, 0, 0), "C": (0, 0, 1, 0), "D": (0, 0, 0, 1),
    "AB": (1, 1, 0, 0), "AC": (1, 0, 1, 0), "AD": (1, 0, 0, 1),
    "BC": (0, 1, 1, 0), "BD": (0, 1, 0, 1), "CD": (0, 0, 1, 1),
    "ABC": (1, 1, 1, 0), "ABD": (1, 1, 0, 1), "ACD": (1, 0, 1, 1), "BCD": (0, 1, 1, 1),
    "ABCD": (1, 1, 1, 1),
}
HELD_OUT_4 = ("AC", "BD", "ABD", "ABCD")                              # never measured in Step 13
TRAIN_12 = tuple(c for c in COMBOS_16 if c not in HELD_OUT_4)         # Step 13 combos (incl. none)
PHI_OF = {name: phi(flags) for name, flags in COMBOS_16.items()}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_runs(path: Path) -> list[dict]:
    """Read a stepNN_runs.csv and check each row's variant name against its flag columns."""
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        flags = tuple(int(r[k]) for k in ("flag_A", "flag_B", "flag_C", "flag_D"))
        if COMBOS_16.get(r["variant"]) != flags:
            raise ValueError(f"{path}: variant {r['variant']!r} inconsistent with flags {flags}")
        if float(r["tps"]) <= 0.0:
            raise ValueError(f"{path}: non-positive TPS in {r['wl_id']}/{r['variant']} rep {r['rep']}")
    return rows


def workload_configs(runs: list[dict]) -> dict[str, dict]:
    """wl_id -> {wl_id, CONFIG_KEYS..., group (if the CSV has it)}; settings must be consistent."""
    out: dict[str, dict] = {}
    for r in runs:
        cfg = {"wl_id": r["wl_id"], **{k: r[k] for k in CONFIG_KEYS}, "group": r.get("group", "")}
        if out.setdefault(r["wl_id"], cfg) != cfg:
            raise ValueError(f"inconsistent settings for workload {r['wl_id']}")
    return out


def cell_mean_ln_tps(runs: list[dict]) -> dict[tuple[str, str], float]:
    """(wl_id, variant) -> mean over all repetitions of ln TPS (= ln of geometric-mean TPS)."""
    acc = defaultdict(list)
    for r in runs:
        acc[(r["wl_id"], r["variant"])].append(math.log(float(r["tps"])))
    return {k: float(np.mean(v)) for k, v in acc.items()}


def workload_features(runs: list[dict], configs: dict[str, dict], wl_ids) -> dict[str, np.ndarray]:
    """wl_id -> x(w). This is the ONLY place measured values enter features, and it
    forwards variant == "none" rows only (build_workload_feature_dict re-checks that)."""
    none_runs = defaultdict(list)
    for r in runs:
        if r["variant"] == "none":
            none_runs[r["wl_id"]].append(r)
    return {w: feature_vector(build_workload_feature_dict(configs[w], none_runs[w])) for w in wl_ids}


def rmse(err) -> float:
    err = np.asarray(err, float)
    return float(np.sqrt(np.mean(err ** 2)))
