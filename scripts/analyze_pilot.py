#!/usr/bin/env python3
"""Analyze Step 6 pilot runs: per-setting dispersion, same-setting A/A check, and 2x2 factorial effects."""

import csv
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

# Two-sided 95% Student-t critical values for integer/fractional df via scipy if available, else exact lookup/interp
def t_crit_95(df: float) -> float:
    try:
        from scipy.stats import t
        return float(t.ppf(0.975, df))
    except Exception:
        # High-accuracy table for df in [4, 8]
        table = {
            4: 2.7764451051977987,
            5: 2.5705818356363146,
            6: 2.4469118511449692,
            7: 2.3646242515927844,
            8: 2.306004135204166,
        }
        lo = max(4, min(8, int(math.floor(df))))
        hi = max(4, min(8, int(math.ceil(df))))
        if lo == hi:
            return table[lo]
        w = df - lo
        return table[lo] * (1.0 - w) + table[hi] * w


def welch_log_effect(tps_with: list[float], tps_without: list[float]) -> dict:
    x = [math.log(v) for v in tps_with]
    y = [math.log(v) for v in tps_without]
    n1, n2 = len(x), len(y)
    mx, my = statistics.mean(x), statistics.mean(y)
    vx = statistics.variance(x)
    vy = statistics.variance(y)
    delta = mx - my
    se2 = vx / n1 + vy / n2
    se = math.sqrt(se2)
    if se == 0.0:
        df = float(n1 + n2 - 2)
        ci_lo = ci_hi = delta
    else:
        num = se2 * se2
        den = ((vx / n1) ** 2) / (n1 - 1) + ((vy / n2) ** 2) / (n2 - 1)
        df = num / den
        tc = t_crit_95(df)
        ci_lo = delta - tc * se
        ci_hi = delta + tc * se
    # Also compute paired-by-rep CI
    diffs = [a - b for a, b in zip(x, y)]
    se_p = statistics.stdev(diffs) / math.sqrt(len(diffs))
    tc_p = t_crit_95(len(diffs) - 1)
    return {
        "delta": delta,
        "ratio": math.exp(delta),
        "pct": (math.exp(delta) - 1.0) * 100.0,
        "ci_lo": ci_lo,
        "ci_hi": ci_hi,
        "df": df,
        "paired_ci_lo": delta - tc_p * se_p,
        "paired_ci_hi": delta + tc_p * se_p,
    }


def main() -> None:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <pilot_runs.csv>", file=sys.stderr)
        sys.exit(2)

    csv_path = Path(sys.argv[1])
    rows = list(csv.DictReader(csv_path.open()))

    by_key = defaultdict(list)
    for r in rows:
        key = (r["phase"], r["cond_id"], r["variant"])
        by_key[key].append(r)

    for k in by_key:
        by_key[k].sort(key=lambda r: int(r["rep"]))

    conds = sorted({r["cond_id"] for r in rows if r["phase"] == "main"})

    print("=== 1. Per-Setting Summary (5 reps x 10s each, no outliers removed) ===")
    for cid in conds:
        print(f"\nCondition: {cid}")
        print(f"  {'Variant':<12} {'Mean TPS':>10} {'SD TPS':>9} {'CV(%)':>7} {'Min TPS':>10} {'Max TPS':>10} {'Mean Abort':>11} {'HW Abort':>10} {'HR Abort':>10}")
        for var in ["none", "A", "B", "AB", "none_retest"]:
            phase = "aa_retest" if var == "none_retest" else "main"
            rs = by_key.get((phase, cid, var), [])
            if not rs:
                continue
            tps_vals = [float(r["tps"]) for r in rs]
            ab_vals = [float(r["abort_rate"]) for r in rs]
            hw_ab = [float(r["hot_write_abort_rate"]) for r in rs if r["hot_write_abort_rate"] != "NA"]
            hr_ab = [float(r["hot_read_abort_rate"]) for r in rs if r["hot_read_abort_rate"] != "NA"]
            m_tps = statistics.mean(tps_vals)
            sd_tps = statistics.stdev(tps_vals)
            cv = (sd_tps / m_tps) * 100.0
            hw_s = f"{statistics.mean(hw_ab):.4f}" if hw_ab else "NA"
            hr_s = f"{statistics.mean(hr_ab):.4f}" if hr_ab else "NA"
            print(
                f"  {var:<12} {m_tps:10.1f} {sd_tps:9.1f} {cv:6.2f}% "
                f"{min(tps_vals):10.0f} {max(tps_vals):10.0f} "
                f"{statistics.mean(ab_vals):11.4f} {hw_s:>10} {hr_s:>10}"
            )

    print("\n=== 2. Same-Setting Comparison (Measurement Noise Floor) ===")
    for cid in conds:
        t1 = [float(r["tps"]) for r in by_key[("main", cid, "none")]]
        t2 = [float(r["tps"]) for r in by_key[("aa_retest", cid, "none_retest")]]
        eff = welch_log_effect(t2, t1)
        print(
            f"  {cid} [none_retest vs none]: "
            f"Delta = {eff['delta']:+.4f} ({eff['pct']:+.2f}%), "
            f"95% CI [{eff['ci_lo']:+.4f}, {eff['ci_hi']:+.4f}] "
            f"(paired [{eff['paired_ci_lo']:+.4f}, {eff['paired_ci_hi']:+.4f}])"
        )
        for var in ["none", "A", "B", "AB"]:
            tv = [math.log(float(r["tps"])) for r in by_key[("main", cid, var)]]
            max_pair = max(abs(a - b) for i, a in enumerate(tv) for j, b in enumerate(tv) if i < j)
            print(f"    within-5rep {var:<4}: SD(log TPS)={statistics.stdev(tv):.4f}, max |log(TPS_i/TPS_j)|={max_pair:.4f}")

    print("\n=== 3. Design Change Effects: Delta = log(TPS_with / TPS_without) & 95% CI ===")
    print(f"  Thresholds: >= +5% gain is Delta >= {math.log(1.05):+.4f}; >= 5% loss is Delta <= {math.log(0.95):+.4f}")
    comparisons = [
        ("Effect of A (without B): A vs none", "A", "none"),
        ("Effect of A (with B):    AB vs B",   "AB", "B"),
        ("Effect of B (without A): B vs none", "B", "none"),
        ("Effect of B (with A):    AB vs A",   "AB", "A"),
    ]
    for label, v_with, v_without in comparisons:
        print(f"\n  {label}")
        for cid in conds:
            tw = [float(r["tps"]) for r in by_key[("main", cid, v_with)]]
            t0 = [float(r["tps"]) for r in by_key[("main", cid, v_without)]]
            eff = welch_log_effect(tw, t0)
            crosses_zero = (eff["ci_lo"] <= 0.0 <= eff["ci_hi"])
            print(
                f"    {cid}: Delta = {eff['delta']:+.4f} (x{eff['ratio']:.3f}, {eff['pct']:+.2f}%), "
                f"Welch 95% CI [{eff['ci_lo']:+.4f}, {eff['ci_hi']:+.4f}], "
                f"Paired 95% CI [{eff['paired_ci_lo']:+.4f}, {eff['paired_ci_hi']:+.4f}], "
                f"zero_crossed={crosses_zero}"
            )


if __name__ == "__main__":
    main()
