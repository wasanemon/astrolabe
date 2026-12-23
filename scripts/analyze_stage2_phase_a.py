#!/usr/bin/env python3
"""
Stage 2 Phase A (48 synthetic workloads x 24 training CC designs, 3,600 runs)
Descriptive & Mechanistic Hypothesis Confrontation Analysis (Step 1 — Zero Model Fitting).
"""

from __future__ import annotations

import csv
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
JOB_DIR = REPO_ROOT / "results" / "stage2_phase_a_train" / "job_72789"
WL_CSV = REPO_ROOT / "workloads" / "stage2_synth_train_48.csv"


def main() -> None:
    wls = {r["wl_id"]: r for r in csv.DictReader(WL_CSV.open())}
    f_rows = list(csv.DictReader((JOB_DIR / "baseline_features_raw.csv").open()))
    t_rows = list(csv.DictReader((JOB_DIR / "target_runs_raw.csv").open()))

    assert len(wls) == 48
    assert len(f_rows) == 144
    assert len(t_rows) == 3456

    feat_acc = defaultdict(lambda: defaultdict(list))
    for r in f_rows:
        for k, v in r.items():
            if k in ("run_seq", "wl_id", "family", "raw_file", "ccbench_sha", "astro_sha", "actual_extime"):
                continue
            feat_acc[r["wl_id"]][k].append(float(v))
    feat = {wl: {k: statistics.mean(vs) for k, vs in d.items()} for wl, d in feat_acc.items()}

    cells = defaultdict(list)
    for r in t_rows:
        cells[(r["wl_id"], r["variant"])].append(r)

    wl_ids = sorted(wls.keys())
    combos = sorted({r["variant"] for r in t_rows})
    assert len(combos) == 24

    y = {}
    sd = {}
    wait_to = {}
    ev_chk = {}
    ev_abt = {}
    for wl in wl_ids:
        base = statistics.mean(float(r["log_tps"]) for r in cells[(wl, "none")])
        for c in combos:
            lt = [float(r["log_tps"]) for r in cells[(wl, c)]]
            y[(wl, c)] = statistics.mean(lt) - base
            sd[(wl, c)] = statistics.pstdev(lt)
            wait_to[(wl, c)] = statistics.mean(int(r["silo_wait_timeout_aborts"]) for r in cells[(wl, c)])
            ev_chk[(wl, c)] = statistics.mean(int(r["silo_early_val_checks"]) for r in cells[(wl, c)])
            ev_abt[(wl, c)] = statistics.mean(int(r["silo_early_val_aborts"]) for r in cells[(wl, c)])

    all_sds = list(sd.values())
    non_col_sds = [sd[k] for k in sd if y[k] >= -4.605]
    col_sds = [sd[k] for k in sd if y[k] < -4.605]
    print("=== 1. REPRODUCIBILITY (3-REP log_tps PSTDEV ACROSS 1,152 CELLS) ===")
    print(f"  All 1,152 cells       : median={statistics.median(all_sds):.4f}, mean={statistics.mean(all_sds):.4f}, p95={sorted(all_sds)[int(0.95*len(all_sds))]:.4f}")
    print(f"  Non-collapse ({len(non_col_sds):4d}) : median={statistics.median(non_col_sds):.4f}, mean={statistics.mean(non_col_sds):.4f}, p95={sorted(non_col_sds)[int(0.95*len(non_col_sds))]:.4f}")
    print(f"  Collapse y<-4.6 ({len(col_sds):2d})  : median={statistics.median(col_sds):.4f}, mean={statistics.mean(col_sds):.4f}")

    print("\n=== 2. BEST DESIGN DISTRIBUTION ACROSS 48 WORKLOADS (BY FAMILY) ===")
    for fam in ["single_hot", "multi_hot", "zipf_skew", "long_read_mixed", "ALL"]:
        sub = [wl for wl in wl_ids if fam == "ALL" or wls[wl]["family"] == fam]
        winners = Counter(max(combos, key=lambda c: y[(wl, c)]) for wl in sub)
        gains = [max(y[(wl, c)] for c in combos) for wl in sub]
        print(f"  {fam:16s} (n={len(sub):2d}): mean_oracle_y={statistics.mean(gains):+.3f} max_oracle_y={max(gains):+.3f} winners={dict(winners.most_common())}")

    print("\n=== 3. MARGINAL & CONDITIONAL EFFECTS BY FAMILY (MEAN [MIN .. MAX], + / - COUNTS |Delta|>=0.05) ===")
    pairs = [
        ("A | none", "none", "A"),
        ("A | B", "B", "AB"),
        ("A | CE", "CE", "ACE"),
        ("B | none", "none", "B"),
        ("B | A", "A", "AB"),
        ("C | none", "none", "C"),
        ("C | A", "A", "AC"),
        ("C | AB", "AB", "ABC"),
        ("D | none", "none", "D"),
        ("D | BC", "BC", "BCD"),
        ("E | none", "none", "E"),
        ("E | A", "A", "AE"),
        ("E | AC", "AC", "ACE"),
    ]
    for label, p0, p1 in pairs:
        deltas_all = [y[(wl, p1)] - y[(wl, p0)] for wl in wl_ids]
        pos = sum(1 for d in deltas_all if d >= 0.05)
        neg = sum(1 for d in deltas_all if d <= -0.05)
        fam_means = []
        for fam in ["single_hot", "multi_hot", "zipf_skew", "long_read_mixed"]:
            sub = [y[(wl, p1)] - y[(wl, p0)] for wl in wl_ids if wls[wl]["family"] == fam]
            fam_means.append(f"{fam[:6]}={statistics.mean(sub):+.2f}")
        print(f"  {label:10s}: all_mean={statistics.mean(deltas_all):+6.3f} [{min(deltas_all):+6.2f}..{max(deltas_all):+6.2f}] (+{pos:2d}/-{neg:2d}) | " + " ".join(fam_means))

    print("\n=== 4. ENVIRONMENT (threads:cpu_cap) EFFECT ON B, C, AB ===")
    for env in [("12", "12"), ("48", "48"), ("96", "96"), ("96", "48")]:
        sub = [wl for wl in wl_ids if (wls[wl]["threads"], wls[wl]["cpu_cap"]) == env]
        b_eff = [y[(wl, "B")] for wl in sub]
        c_eff = [y[(wl, "C")] for wl in sub]
        ab_eff = [y[(wl, "AB")] for wl in sub]
        bc_minus_b = [y[(wl, "C")] - y[(wl, "B")] for wl in sub]
        wto_b = [wait_to[(wl, "B")] for wl in sub]
        print(f"  env {env[0]:>2s}:{env[1]:<2s} (n={len(sub):2d}): mean_y(B)={statistics.mean(b_eff):+.3f} mean_y(C)={statistics.mean(c_eff):+.3f} "
              f"mean(C-B)={statistics.mean(bc_minus_b):+.3f} mean_y(AB)={statistics.mean(ab_eff):+.3f} mean_wait_to(B)={statistics.mean(wto_b):.0f}")

    print("\n=== 5. HYPOTHESIS H1 CHECK: single_hot & multi_hot[canonical] AB WINS vs LOSSES ===")
    for wl in wl_ids:
        w = wls[wl]
        if w["family"] == "single_hot" or (w["family"] == "multi_hot" and w["multi_hot_order"] == "canonical"):
            print(f"  {wl} [{w['family']:10s}] th={w['threads']:>2s}/{w['cpu_cap']:<2s} ops={w['max_ope']:>2s} hot={w['hot_num']:>2s} "
                  f"pos={w['hot_pos']:4s} ronly={w['hot_ronly_ratio']:>2s}% mh={w['multi_hot_cnt']} | "
                  f"y(A)={y[(wl,'A')]:+6.2f} y(B)={y[(wl,'B')]:+6.2f} y(AB)={y[(wl,'AB')]:+6.2f} y(C)={y[(wl,'C')]:+6.2f} "
                  f"wait_to(AB)={wait_to[(wl,'AB')]:8.0f}")

    print("\n=== 6. HYPOTHESIS H3 CHECK: D (EARLY VALIDATION) WINS & LOSSES ===")
    d_list = sorted([(y[(wl, "D")], wl) for wl in wl_ids])
    print("  Worst 5 D | none:")
    for val, wl in d_list[:5]:
        w = wls[wl]
        print(f"    {wl} [{w['family']:15s}] y(D)={val:+.3f} ops={w['max_ope']} long={w['long_tx_pct']}%x{w['long_ops']}(scan={w['use_scan']}) pos={w['hot_pos']} rel_pos={feat[wl]['first_conflict_rel_pos']:.2f} ev_abt/chk={ev_abt[(wl,'D')]/max(1,ev_chk[(wl,'D')]):.3f}")
    print("  Best 8 D | none:")
    for val, wl in reversed(d_list[-8:]):
        w = wls[wl]
        print(f"    {wl} [{w['family']:15s}] y(D)={val:+.3f} ops={w['max_ope']} long={w['long_tx_pct']}%x{w['long_ops']}(scan={w['use_scan']}) pos={w['hot_pos']} rel_pos={feat[wl]['first_conflict_rel_pos']:.2f} ev_abt/chk={ev_abt[(wl,'D')]/max(1,ev_chk[(wl,'D')]):.3f}")


if __name__ == "__main__":
    main()
