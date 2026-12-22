#!/usr/bin/env python3
"""Pre-registered statistical analysis script for Step 8 / Step 9 (36 conditions x 4 variants x 5 reps)."""

import csv
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

GAIN_THRESH = math.log(1.05)  # +0.04879016416943205 (+5%)
LOSS_THRESH = math.log(0.95)  # -0.05129329438755058 (-5%)
EXPECTED_SHA = "54c42319a2692848425a5b9949a36d6dfece769b"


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


def welch_log_effect(rows_with: list[dict], rows_without: list[dict]) -> dict:
    rw = sorted(rows_with, key=lambda r: int(r["rep"]))
    r0 = sorted(rows_without, key=lambda r: int(r["rep"]))
    x = [math.log(float(r["tps"])) for r in rw]
    y = [math.log(float(r["tps"])) for r in r0]
    assert len(x) == 5 and len(y) == 5
    mx, my = statistics.mean(x), statistics.mean(y)
    vx, vy = statistics.variance(x), statistics.variance(y)
    delta = mx - my
    se2 = vx / 5.0 + vy / 5.0
    if se2 == 0.0:
        df = 8.0
        ci_lo = ci_hi = delta
    else:
        se = math.sqrt(se2)
        df = (se2 * se2) / (((vx / 5.0) ** 2) / 4.0 + ((vy / 5.0) ** 2) / 4.0)
        tc = t_crit_95(df)
        ci_lo = delta - tc * se
        ci_hi = delta + tc * se

    diffs = [a - b for a, b in zip(x, y)]
    sd_d = statistics.stdev(diffs)
    se_p = sd_d / math.sqrt(5.0)
    tc_p = t_crit_95(4.0)

    return {
        "delta": delta,
        "ratio": math.exp(delta),
        "pct": (math.exp(delta) - 1.0) * 100.0,
        "ci_lo": ci_lo,
        "ci_hi": ci_hi,
        "df": df,
        "paired_ci_lo": delta - tc_p * se_p,
        "paired_ci_hi": delta + tc_p * se_p,
        "gain_5pct_sig": (delta >= GAIN_THRESH and ci_lo > 0.0),
        "loss_5pct_sig": (delta <= LOSS_THRESH and ci_hi < 0.0),
    }


def main() -> None:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <step8_results_dir>", file=sys.stderr)
        sys.exit(2)

    out_dir = Path(sys.argv[1])
    main_csv = out_dir / "main_runs.csv"
    retest_csv = out_dir / "retest_runs.csv"

    main_rows = list(csv.DictReader(main_csv.open()))
    retest_rows = list(csv.DictReader(retest_csv.open())) if retest_csv.exists() else []

    if len(main_rows) != 720:
        raise RuntimeError(f"Expected 720 main runs, found {len(main_rows)}")

    bad_extime = [r for r in main_rows + retest_rows if r["actual_extime"] != "10"]
    bad_sha = [r for r in main_rows + retest_rows if r["ccbench_sha"] != EXPECTED_SHA]
    if bad_extime:
        raise RuntimeError(f"Found {len(bad_extime)} runs with actual_extime != 10")
    if bad_sha:
        raise RuntimeError(f"Found {len(bad_sha)} runs with unexpected SHA")

    by_cv = defaultdict(list)
    cond_meta = {}
    for r in main_rows:
        cid = r["cond_id"]
        by_cv[(cid, r["variant"])].append(r)
        cond_meta[cid] = (
            r["hot_pos"],
            int(r["max_ope"]),
            int(r["hot_num"]),
            int(r["hot_ronly_ratio"]),
        )

    assert len(cond_meta) == 36
    for cid in cond_meta:
        for var in ["none", "A", "B", "AB"]:
            if len(by_cv[(cid, var)]) != 5:
                raise RuntimeError(f"Cell {(cid, var)} has {len(by_cv[(cid, var)])} runs != 5")

    sorted_cids = sorted(
        cond_meta.keys(),
        key=lambda c: (
            0 if cond_meta[c][0] == "head" else 1,
            cond_meta[c][1],
            cond_meta[c][2],
            cond_meta[c][3],
        ),
    )

    # 1. Write summary_36x4.csv
    summary_csv = out_dir / "summary_36x4.csv"
    with summary_csv.open("w", newline="") as sf:
        sw = csv.writer(sf)
        sw.writerow([
            "cond_id", "hot_pos", "max_ope", "hot_num", "hot_ronly_ratio", "variant",
            "mean_tps", "geomean_tps", "sd_tps", "cv_pct", "min_tps", "max_tps",
            "mean_abort_rate", "mean_hw_tps", "mean_hw_abort_rate",
            "mean_hr_tps", "mean_hr_abort_rate",
        ])
        for cid in sorted_cids:
            pos, ope, hot, ronly = cond_meta[cid]
            for var in ["none", "A", "B", "AB"]:
                rs = by_cv[(cid, var)]
                tps = [float(r["tps"]) for r in rs]
                ab = [float(r["abort_rate"]) for r in rs]
                hw_tps = [float(r["hot_write_commits"]) / float(r["extime"]) for r in rs]
                hr_tps = [float(r["hot_read_commits"]) / float(r["extime"]) for r in rs]
                hw_ab = [float(r["hot_write_abort_rate"]) for r in rs if r["hot_write_abort_rate"] != "NA"]
                hr_ab = [float(r["hot_read_abort_rate"]) for r in rs if r["hot_read_abort_rate"] != "NA"]
                m_tps = statistics.mean(tps)
                gm_tps = math.exp(statistics.mean(math.log(v) for v in tps))
                sd_tps = statistics.stdev(tps)
                sw.writerow([
                    cid, pos, ope, hot, ronly, var,
                    f"{m_tps:.2f}", f"{gm_tps:.2f}", f"{sd_tps:.2f}", f"{sd_tps/m_tps*100:.3f}",
                    f"{min(tps):.0f}", f"{max(tps):.0f}",
                    f"{statistics.mean(ab):.4f}",
                    f"{statistics.mean(hw_tps):.2f}",
                    f"{statistics.mean(hw_ab):.4f}" if hw_ab else "NA",
                    f"{statistics.mean(hr_tps):.2f}",
                    f"{statistics.mean(hr_ab):.4f}" if hr_ab else "NA",
                ])

    # 2. Compute all 4 effects across all 36 conditions & write effects_36x4.csv
    effect_defs = [
        ("A_no_B",   "A vs none (Effect of A without B)", "A",  "none"),
        ("A_with_B", "AB vs B   (Effect of A with B)",    "AB", "B"),
        ("B_no_A",   "B vs none (Effect of B without A)", "B",  "none"),
        ("B_with_A", "AB vs A   (Effect of B with A)",    "AB", "A"),
    ]

    eff_table = {}
    effects_csv = out_dir / "effects_36x4.csv"
    with effects_csv.open("w", newline="") as ef:
        ew = csv.writer(ef)
        ew.writerow([
            "effect_id", "cond_id", "hot_pos", "max_ope", "hot_num", "hot_ronly_ratio",
            "delta_log", "speed_ratio", "pct_change", "welch_ci_lo", "welch_ci_hi",
            "paired_ci_lo", "paired_ci_hi", "gain_5pct_sig", "loss_5pct_sig",
        ])
        for eid, _, vw, v0 in effect_defs:
            for cid in sorted_cids:
                pos, ope, hot, ronly = cond_meta[cid]
                res = welch_log_effect(by_cv[(cid, vw)], by_cv[(cid, v0)])
                eff_table[(eid, cid)] = res
                ew.writerow([
                    eid, cid, pos, ope, hot, ronly,
                    f"{res['delta']:.6f}", f"{res['ratio']:.4f}", f"{res['pct']:.2f}",
                    f"{res['ci_lo']:.6f}", f"{res['ci_hi']:.6f}",
                    f"{res['paired_ci_lo']:.6f}", f"{res['paired_ci_hi']:.6f}",
                    int(res["gain_5pct_sig"]), int(res["loss_5pct_sig"]),
                ])

    # Parse retest runs if present
    retest_by_cv = defaultdict(list)
    for r in retest_rows:
        retest_by_cv[(r["cond_id"], r["variant"])].append(r)

    print("=== INTEGRITY AUDIT ===")
    all_cvs = []
    for cid in sorted_cids:
        for var in ["none", "A", "B", "AB"]:
            tps = [float(r["tps"]) for r in by_cv[(cid, var)]]
            all_cvs.append(statistics.stdev(tps) / statistics.mean(tps) * 100.0)
    print(f"Main runs: {len(main_rows)}/720, Retest runs: {len(retest_rows)}, all actual_extime=10, SHA={EXPECTED_SHA}")
    print(f"Per-cell CV(%) across 144 cells: median={statistics.median(all_cvs):.2f}%, mean={statistics.mean(all_cvs):.2f}%, max={max(all_cvs):.2f}%")

    print("\n=== REVERSAL VERDICTS (Pre-registered Criterion: >=+5% gain & >=5% loss, Welch 95% CIs exclude 0, retest preserves direction) ===")
    for eid, elabel, vw, v0 in effect_defs:
        gains = [(eff_table[(eid, c)]["delta"], c) for c in sorted_cids if eff_table[(eid, c)]["gain_5pct_sig"]]
        losses = [(eff_table[(eid, c)]["delta"], c) for c in sorted_cids if eff_table[(eid, c)]["loss_5pct_sig"]]
        all_deltas = [(eff_table[(eid, c)]["delta"], c) for c in sorted_cids]
        max_d, max_c = max(all_deltas)
        min_d, min_c = min(all_deltas)
        print(f"\n[{eid}] {elabel}")
        print(
            f"  Range across 36 conditions: min Delta={min_d:+.4f} ({eff_table[(eid, min_c)]['pct']:+.2f}%) at {min_c} "
            f"CI [{eff_table[(eid, min_c)]['ci_lo']:+.4f}, {eff_table[(eid, min_c)]['ci_hi']:+.4f}]"
        )
        print(
            f"                              max Delta={max_d:+.4f} ({eff_table[(eid, max_c)]['pct']:+.2f}%) at {max_c} "
            f"CI [{eff_table[(eid, max_c)]['ci_lo']:+.4f}, {eff_table[(eid, max_c)]['ci_hi']:+.4f}]"
        )
        print(f"  Qualifying >=+5% gain conditions ({len(gains)}): {[f'{c} ({d:+.4f})' for d, c in sorted(gains, reverse=True)]}")
        print(f"  Qualifying >=5%  loss conditions ({len(losses)}): {[f'{c} ({d:+.4f})' for d, c in sorted(losses)[:6]]}{' ...' if len(losses) > 6 else ''}")

        if gains and losses:
            gains.sort(reverse=True)
            losses.sort()
            g_cid = gains[0][1]
            l_cid = losses[0][1]
            has_g_retest = len(retest_by_cv.get((g_cid, vw), [])) == 5 and len(retest_by_cv.get((g_cid, v0), [])) == 5
            has_l_retest = len(retest_by_cv.get((l_cid, vw), [])) == 5 and len(retest_by_cv.get((l_cid, v0), [])) == 5
            if has_g_retest and has_l_retest:
                rg = welch_log_effect(retest_by_cv[(g_cid, vw)], retest_by_cv[(g_cid, v0)])
                rl = welch_log_effect(retest_by_cv[(l_cid, vw)], retest_by_cv[(l_cid, v0)])
                same_dir = (rg["delta"] > 0.0 and rl["delta"] < 0.0)
                print(
                    f"  Retest best gain ({g_cid}): Delta={rg['delta']:+.4f} ({rg['pct']:+.2f}%) "
                    f"CI [{rg['ci_lo']:+.4f}, {rg['ci_hi']:+.4f}]"
                )
                print(
                    f"  Retest best loss ({l_cid}): Delta={rl['delta']:+.4f} ({rl['pct']:+.2f}%) "
                    f"CI [{rl['ci_lo']:+.4f}, {rl['ci_hi']:+.4f}]"
                )
                print(f"  >>> VERDICT: {'REVERSAL CONFIRMED (入れ替わり成立)' if same_dir else 'NOT CONFIRMED ON RETEST'}")
            else:
                print(f"  >>> VERDICT: CANDIDATE PAIR FOUND ({g_cid} vs {l_cid}), AWAITING RETEST")
        else:
            print("  >>> VERDICT: NO REVERSAL (入れ替わり不成立)")

    print("\n=== FULL 36-CONDITION TABLE (Mean TPS & 4 Effects Delta [Welch 95% CI]) ===")
    header = (
        f"{'Condition':<26} {'none':>9} {'A':>9} {'B':>9} {'AB':>9} | "
        f"{'A|noB':>8} {'A|B':>8} {'B|noA':>8} {'B|A':>8} {'Inter':>8}"
    )
    print(header)
    print("-" * len(header))
    for cid in sorted_cids:
        t_none = statistics.mean(float(r["tps"]) for r in by_cv[(cid, "none")])
        t_a    = statistics.mean(float(r["tps"]) for r in by_cv[(cid, "A")])
        t_b    = statistics.mean(float(r["tps"]) for r in by_cv[(cid, "B")])
        t_ab   = statistics.mean(float(r["tps"]) for r in by_cv[(cid, "AB")])
        da0 = eff_table[("A_no_B", cid)]["delta"]
        da1 = eff_table[("A_with_B", cid)]["delta"]
        db0 = eff_table[("B_no_A", cid)]["delta"]
        db1 = eff_table[("B_with_A", cid)]["delta"]
        inter = da1 - da0
        print(
            f"{cid:<26} {t_none:9.0f} {t_a:9.0f} {t_b:9.0f} {t_ab:9.0f} | "
            f"{da0:+8.4f} {da1:+8.4f} {db0:+8.4f} {db1:+8.4f} {inter:+8.4f}"
        )


if __name__ == "__main__":
    main()
