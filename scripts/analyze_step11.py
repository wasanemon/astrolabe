#!/usr/bin/env python3
"""Pre-registered analysis script for Step 11 confirmation experiments (11-a cache & 11-b backoff)."""

import csv
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

GAIN_THRESH = math.log(1.05)  # +0.04879016416943205


def t_crit_95(df: float) -> float:
    try:
        from scipy.stats import t
        return float(t.ppf(0.975, df))
    except Exception:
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


def welch_ci(rows_w: list[dict], rows_0: list[dict]) -> dict:
    rw = sorted(rows_w, key=lambda r: int(r["rep"]))
    r0 = sorted(rows_0, key=lambda r: int(r["rep"]))
    x = [math.log(float(r["tps"])) for r in rw]
    y = [math.log(float(r["tps"])) for r in r0]
    assert len(x) == 5 and len(y) == 5
    delta = statistics.mean(x) - statistics.mean(y)
    vx, vy = statistics.variance(x), statistics.variance(y)
    se2 = vx / 5.0 + vy / 5.0
    if se2 == 0.0:
        df = 8.0
        lo = hi = delta
    else:
        se = math.sqrt(se2)
        df = (se2 * se2) / (((vx / 5.0) ** 2) / 4.0 + ((vy / 5.0) ** 2) / 4.0)
        tc = t_crit_95(df)
        lo, hi = delta - tc * se, delta + tc * se
    return {
        "delta": delta,
        "pct": (math.exp(delta) - 1.0) * 100.0,
        "ci_lo": lo,
        "ci_hi": hi,
    }


def main() -> None:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <step11_results_dir>", file=sys.stderr)
        sys.exit(2)

    out_dir = Path(sys.argv[1])
    rows_a = list(csv.DictReader((out_dir / "exp11a_runs.csv").open()))
    rows_b = list(csv.DictReader((out_dir / "exp11b_runs.csv").open()))
    assert len(rows_a) == 40 and len(rows_b) == 60
    assert all(r["actual_extime"] == "10" for r in rows_a + rows_b)

    print("=== STEP 11-a: Long-tx Loss Mechanism (Cache Reuse vs Cold Reroll) ===")
    by_a = defaultdict(list)
    for r in rows_a:
        by_a[(int(r["hot_num"]), int(r["reroll_cold"]), r["variant"])].append(r)

    for hot in [1, 8]:
        n1 = by_a[(hot, 0, "none")]
        a1 = by_a[(hot, 0, "A")]
        n2 = by_a[(hot, 1, "none")]
        a2 = by_a[(hot, 1, "A")]
        e1 = welch_ci(a1, n1)
        e2 = welch_ci(a2, n2)
        ratio_mag = abs(e2["delta"]) / abs(e1["delta"])
        cache_is_main = abs(e2["delta"]) <= 0.5 * abs(e1["delta"])
        print(f"\n  hot_num={hot} (pos=head, max_ope=32, ronly=0%):")
        print(
            f"    (1) Same retry:    none={statistics.mean(float(r['tps']) for r in n1):,.1f} TPS "
            f"(abort {statistics.mean(float(r['abort_rate']) for r in n1):.4f}), "
            f"A={statistics.mean(float(r['tps']) for r in a1):,.1f} TPS "
            f"(abort {statistics.mean(float(r['abort_rate']) for r in a1):.4f})"
        )
        print(f"        Delta_1 = {e1['delta']:+.4f} ({e1['pct']:+.2f}%), 95% CI [{e1['ci_lo']:+.4f}, {e1['ci_hi']:+.4f}]")
        print(
            f"    (2) Reroll cold:   none={statistics.mean(float(r['tps']) for r in n2):,.1f} TPS "
            f"(abort {statistics.mean(float(r['abort_rate']) for r in n2):.4f}), "
            f"A={statistics.mean(float(r['tps']) for r in a2):,.1f} TPS "
            f"(abort {statistics.mean(float(r['abort_rate']) for r in a2):.4f})"
        )
        print(f"        Delta_2 = {e2['delta']:+.4f} ({e2['pct']:+.2f}%), 95% CI [{e2['ci_lo']:+.4f}, {e2['ci_hi']:+.4f}]")
        print(
            f"    |Delta_2| / |Delta_1| = {ratio_mag:.3f} "
            f"-> Verdict (<= 0.50 means cache is main cause): "
            f"{'CACHE IS MAIN CAUSE (キャッシュが主な原因)' if cache_is_main else 'NOT <= 0.50 (キャッシュだけでは半分以下にならない)'}"
        )

    print("\n=== STEP 11-b: Does A's Gain Survive Backoff? (max_ope=4, ronly=0%) ===")
    by_b = defaultdict(list)
    for r in rows_b:
        by_b[(r["cond_id"], r["variant"])].append(r)

    for cid in ["pos_tail_ope4_hot1_r0", "pos_tail_ope4_hot8_r0", "pos_head_ope4_hot1_r0"]:
        r_none = by_b[(cid, "none")]
        r_a    = by_b[(cid, "A")]
        r_c    = by_b[(cid, "C")]
        r_ac   = by_b[(cid, "AC")]
        e_nobo = welch_ci(r_a, r_none)
        e_bo   = welch_ci(r_ac, r_c)
        survives = (e_bo["delta"] >= GAIN_THRESH and e_bo["ci_lo"] > 0.0)
        print(f"\n  {cid}:")
        print(
            f"    Backoff OFF: none={statistics.mean(float(r['tps']) for r in r_none):,.1f}, "
            f"A={statistics.mean(float(r['tps']) for r in r_a):,.1f} "
            f"-> Delta={e_nobo['delta']:+.4f} ({e_nobo['pct']:+.2f}%), 95% CI [{e_nobo['ci_lo']:+.4f}, {e_nobo['ci_hi']:+.4f}]"
        )
        print(
            f"    Backoff ON:  C(none+BO)={statistics.mean(float(r['tps']) for r in r_c):,.1f}, "
            f"AC(A+BO)={statistics.mean(float(r['tps']) for r in r_ac):,.1f} "
            f"-> Delta={e_bo['delta']:+.4f} ({e_bo['pct']:+.2f}%), 95% CI [{e_bo['ci_lo']:+.4f}, {e_bo['ci_hi']:+.4f}]"
        )
        print(
            f"    -> Verdict (Delta >= +0.0488 & CI_lo > 0): "
            f"{'REMAINS (残る)' if survives else 'DOES NOT REMAIN (残らない)'}"
        )


if __name__ == "__main__":
    main()
