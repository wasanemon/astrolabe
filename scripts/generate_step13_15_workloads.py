#!/usr/bin/env python3
"""Fixed-seed stratified workload generator for Astrolabe Stage 1b (Steps 13-16).

Generates and freezes BEFORE Step 13 measurements:
  1. workloads/step13_train_48.csv (48 training workloads)
  2. workloads/step15_val_24.csv   (24 validation workloads: 12 interpolation + 12 mid-position)

Sampling uses fixed random seed 20261223 and enforces exact near-uniform 1-way
marginal counts ([floor(N/k), ceil(N/k)]) for every parameter value, plus
balanced 2-way pairwise coverage via deterministic fixed-seed swap optimization.
"""

from __future__ import annotations

import csv
import itertools
import math
import random
from collections import Counter
from pathlib import Path

FIXED_SEED = 20261223
ATTRS = ("hot_pos", "max_ope", "hot_num", "hot_ronly_ratio", "tuple_num")


def select_balanced(
    domains: dict[str, list],
    n_select: int,
    rng: random.Random,
    n_iters: int = 40000,
) -> list[tuple]:
    keys = list(ATTRS)
    grid = list(itertools.product(*(domains[k] for k in keys)))
    if n_select > len(grid):
        raise ValueError(f"Cannot select {n_select} distinct rows from {len(grid)}")

    rng.shuffle(grid)
    chosen = list(grid[:n_select])
    pool = list(grid[n_select:])

    bounds = {}
    for idx, k in enumerate(keys):
        m = len(domains[k])
        bounds[idx] = (n_select // m, math.ceil(n_select / m), m)

    pair_ideals = {}
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            pair_ideals[(i, j)] = n_select / (len(domains[keys[i]]) * len(domains[keys[j]]))

    def score(items: list[tuple]) -> tuple[int, float]:
        v1 = 0
        for idx, (lo, hi, _) in bounds.items():
            cnt = Counter(x[idx] for x in items)
            for val in domains[keys[idx]]:
                c = cnt[val]
                if c < lo:
                    v1 += (lo - c) ** 2
                elif c > hi:
                    v1 += (c - hi) ** 2

        v2 = 0.0
        for (i, j), ideal in pair_ideals.items():
            if len(domains[keys[i]]) == 1 or len(domains[keys[j]]) == 1:
                continue
            cnt2 = Counter((x[i], x[j]) for x in items)
            for va in domains[keys[i]]:
                for vb in domains[keys[j]]:
                    d = cnt2[(va, vb)] - ideal
                    v2 += d * d
        return (v1, round(v2, 9))

    cur_score = score(chosen)
    for _ in range(n_iters):
        ci = rng.randrange(n_select)
        pi = rng.randrange(len(pool))
        old_c = chosen[ci]
        chosen[ci] = pool[pi]
        new_score = score(chosen)
        if new_score <= cur_score:
            pool[pi] = old_c
            cur_score = new_score
        else:
            chosen[ci] = old_c

    if cur_score[0] != 0:
        raise RuntimeError(f"Failed to satisfy exact 1-way marginal balance: {cur_score}")

    # Deterministic canonical order is NOT applied to wipe out randomness, or keep shuffled
    # order? Sort by attributes for readable IDs while selection set itself is fixed-seed random.
    chosen_sorted = sorted(
        chosen,
        key=lambda x: (
            {"head": 0, "mid": 1, "tail": 2}[x[0]],
            x[1],
            x[2],
            x[3],
            x[4],
        ),
    )
    assert len(set(chosen_sorted)) == n_select
    return chosen_sorted


def audit_marginals(label: str, domains: dict[str, list], rows: list[tuple]) -> None:
    print(f"=== {label} (N={len(rows)}) ===")
    for idx, k in enumerate(ATTRS):
        cnt = Counter(r[idx] for r in rows)
        summary = ", ".join(f"{v}:{cnt[v]}" for v in domains[k])
        lo = len(rows) // len(domains[k])
        hi = math.ceil(len(rows) / len(domains[k]))
        for v in domains[k]:
            assert lo <= cnt[v] <= hi, f"Marginal out of [{lo}, {hi}] for {k}={v}: {cnt[v]}"
        print(f"  {k:16s} (target {lo}..{hi}): {summary}")


def main() -> None:
    repo = Path(__file__).resolve().parent.parent
    out_dir = repo / "workloads"
    out_dir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(FIXED_SEED)

    train_domains = {
        "hot_pos": ["head", "tail"],
        "max_ope": [4, 8, 16, 32],
        "hot_num": [1, 2, 8, 32, 64],
        "hot_ronly_ratio": [0, 25, 50, 75, 90],
        "tuple_num": [100000, 1000000],
    }
    val_interp_domains = {
        "hot_pos": ["head", "tail"],
        "max_ope": [6, 12, 24],
        "hot_num": [4, 16],
        "hot_ronly_ratio": [10, 60],
        "tuple_num": [100000, 1000000],
    }
    val_mid_domains = {
        "hot_pos": ["mid"],
        "max_ope": [4, 8, 16, 32],
        "hot_num": [1, 2, 8, 32, 64],
        "hot_ronly_ratio": [0, 25, 50, 75, 90],
        "tuple_num": [100000, 1000000],
    }

    train_48 = select_balanced(train_domains, 48, rng)
    val_interp_12 = select_balanced(val_interp_domains, 12, rng)
    val_mid_12 = select_balanced(val_mid_domains, 12, rng)

    assert set(train_48).isdisjoint(val_interp_12)
    assert set(train_48).isdisjoint(val_mid_12)
    assert set(val_interp_12).isdisjoint(val_mid_12)

    audit_marginals("Step 13 Training Workloads", train_domains, train_48)
    audit_marginals("Step 15 Validation Group 1 (interp_12)", val_interp_domains, val_interp_12)
    audit_marginals("Step 15 Validation Group 2 (mid_12)", val_mid_domains, val_mid_12)

    train_csv = out_dir / "step13_train_48.csv"
    with train_csv.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["wl_id", "split", "group", *ATTRS, "seed"])
        for idx, r in enumerate(train_48, start=1):
            w.writerow([f"T{idx:02d}", "train", "train_48", *r, FIXED_SEED])

    val_csv = out_dir / "step15_val_24.csv"
    with val_csv.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["wl_id", "split", "group", *ATTRS, "seed"])
        for idx, r in enumerate(val_interp_12, start=1):
            w.writerow([f"V{idx:02d}", "val", "interp_12", *r, FIXED_SEED])
        for idx, r in enumerate(val_mid_12, start=13):
            w.writerow([f"V{idx:02d}", "val", "mid_12", *r, FIXED_SEED])

    print(f"\nWrote {train_csv} ({len(train_48)} rows) and {val_csv} ({len(val_interp_12) + len(val_mid_12)} rows).")


if __name__ == "__main__":
    main()
