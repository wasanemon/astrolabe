#!/usr/bin/env python3
"""
Stage 2 deterministic CSV-to-CLI mapper, compile-option verifier, and 76-row smoke runner.
Shared across local pre-flight audits and Sirius PBS measurement scripts.
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

# Canonical 32 combinations: name -> (A, B, C, D, E)
ALL_32_COMBOS: Dict[str, Tuple[int, int, int, int, int]] = {}
for mask in range(32):
    a = (mask >> 0) & 1
    b = (mask >> 1) & 1
    c = (mask >> 2) & 1
    d = (mask >> 3) & 1
    e = (mask >> 4) & 1
    letters = "".join(
        ch for ch, bit in zip(("A", "B", "C", "D", "E"), (a, b, c, d, e)) if bit
    )
    name = letters if letters else "none"
    ALL_32_COMBOS[name] = (a, b, c, d, e)

TRAIN_24_NAMES: List[str] = [
    "none", "A", "B", "C", "D", "E",
    "AB", "AC", "AE", "BC", "BD", "CD", "CE", "DE",
    "ABC", "ABD", "ABE", "ACE", "BCD", "BCE", "CDE",
    "ACDE", "BCDE", "ABCDE",
]

HOLDOUT_8_NAMES: List[str] = [
    "AD", "BE", "ACD", "ADE", "BDE", "ABCD", "ABCE", "ABDE",
]

assert set(TRAIN_24_NAMES) | set(HOLDOUT_8_NAMES) == set(ALL_32_COMBOS.keys())
assert not (set(TRAIN_24_NAMES) & set(HOLDOUT_8_NAMES))


def sirius_numactl_prefix(cpu_cap: int, cores_per_numa: int = 24) -> List[str]:
    n_nodes = max(1, math.ceil(cpu_cap / cores_per_numa))
    if n_nodes == 1:
        return ["numactl", "--membind=0"]
    nodes_str = ",".join(str(i) for i in range(n_nodes))
    return ["numactl", f"--interleave={nodes_str}"]


def build_cli_args(
    row: Dict[str, str],
    clocks_per_us: int,
    extime_sec: int,
    record_baseline_features: bool = False,
    local_max_threads: int | None = None,
) -> Tuple[str, List[str]]:
    """
    Returns (binary_basename, cli_flags) for a row from any of the 3 Stage 2 CSVs.
    If local_max_threads is set (for cygnus smoke checks only), threads and cpu_cap
    (and BoMB per-type thread counts) are scaled down proportionally while preserving
    oversubscription and non-zero thread types.
    """
    threads = int(row["threads"])
    cpu_cap = int(row["cpu_cap"])

    scale = 1.0
    if local_max_threads is not None and threads > local_max_threads:
        scale = local_max_threads / float(threads)
        new_threads = max(4, int(round(threads * scale)))
        new_cap = max(2, int(round(cpu_cap * scale)))
        if threads > cpu_cap and new_threads <= new_cap:
            new_cap = max(1, new_threads // 2)
        threads, cpu_cap = new_threads, new_cap

    feat_str = "true" if record_baseline_features else "false"
    common = [
        f"-clocks_per_us={clocks_per_us}",
        f"-extime={extime_sec}",
        f"-thread_num={threads}",
        f"-cpu_cap={cpu_cap}",
        f"-record_baseline_features={feat_str}",
    ]

    if "family" in row:
        fam = row["family"]
        flags = common + [
            f"-ycsb_workload_mode={fam}",
            f"-ycsb_tuple_num={int(row['tuple_num'])}",
        ]
        if fam == "single_hot":
            flags += [
                f"-ycsb_max_ope={int(row['max_ope'])}",
                f"-ycsb_hot_num={int(row['hot_num'])}",
                f"-ycsb_hot_pos={row['hot_pos']}",
                f"-ycsb_hot_ronly_ratio={int(row['hot_ronly_ratio'])}",
            ]
        elif fam == "multi_hot":
            flags += [
                f"-ycsb_max_ope={int(row['max_ope'])}",
                f"-ycsb_hot_num={int(row['hot_num'])}",
                f"-ycsb_hot_pos={row['hot_pos']}",
                f"-ycsb_hot_ronly_ratio={int(row['hot_ronly_ratio'])}",
                f"-ycsb_multi_hot_cnt={int(row['multi_hot_cnt'])}",
                f"-ycsb_multi_hot_order={row['multi_hot_order']}",
            ]
        elif fam == "zipf_skew":
            flags += [
                f"-ycsb_max_ope={int(row['max_ope'])}",
                f"-ycsb_zipf_skew={float(row['zipf_theta']):.2f}",
                f"-ycsb_rratio={int(row['rratio'])}",
            ]
        elif fam == "long_read_mixed":
            use_scan_str = "true" if int(row["use_scan"]) == 1 else "false"
            flags += [
                f"-ycsb_long_tx_pct={int(row['long_tx_pct'])}",
                f"-ycsb_long_ops={int(row['long_ops'])}",
                f"-ycsb_short_ops={int(row['short_ops'])}",
                f"-ycsb_hot_window={int(row['hot_window'])}",
                f"-ycsb_use_scan={use_scan_str}",
            ]
        else:
            raise ValueError(f"Unknown synthetic family: {fam}")
        return "ycsb_silo.exe", flags

    bench = row["benchmark"]
    if bench == "tpcc":
        flags = common + [
            f"-tpcc_num_wh={int(row['tpcc_num_wh'])}",
        ]
        return "tpcc_silo.exe", flags

    if bench == "bomb":
        l1 = int(row["bomb_l1_th"])
        s1 = int(row["bomb_s1_th"])
        s2 = int(row["bomb_s2_th"])
        s3 = int(row["bomb_s3_th"])
        s4 = int(row["bomb_s4_th"])
        s5 = int(row["bomb_s5_th"])
        assert l1 + s1 + s2 + s3 + s4 + s5 == int(row["threads"]), (
            f"BoMB thread sum mismatch in {row['wl_id']}"
        )
        if local_max_threads is not None and scale < 1.0:
            # Preserve at least 1 thread for every active BoMB tx type (including implicit S5)
            l1_s = 1 if l1 > 0 else 0
            s3_s = 1 if s3 > 0 else 0
            s4_s = 1 if s4 > 0 else 0
            s5_s = 1 if s5 > 0 else 0
            rem = max(2, threads - (l1_s + s3_s + s4_s + s5_s))
            s1_s = max(1, int(round(rem * (s1 / max(1, s1 + s2)))))
            s2_s = max(1, rem - s1_s)
            threads_adj = l1_s + s1_s + s2_s + s3_s + s4_s + s5_s
            common[2] = f"-thread_num={threads_adj}"
            l1, s1, s2, s3, s4 = l1_s, s1_s, s2_s, s3_s, s4_s

        flags = common + [
            "-bomb_mixed_mode=false",
            "-bomb_rate_control=false",
            "-bomb_interactive_ms=0",
            f"-bomb_factory_size={int(row['bomb_factory_size'])}",
            f"-bomb_product_size={int(row['bomb_product_size'])}",
            f"-bomb_work_size={int(row['bomb_work_size'])}",
            f"-bomb_material_size={int(row['bomb_material_size'])}",
            f"-bomb_base_product_size_per_factory={int(row['bomb_base_product_size_per_factory'])}",
            f"-bomb_mc_update_size={int(row['bomb_mc_update_size'])}",
            f"-bomb_l1_thread_num={l1}",
            f"-bomb_s1_thread_num={s1}",
            f"-bomb_s2_thread_num={s2}",
            f"-bomb_s3_thread_num={s3}",
            f"-bomb_s4_thread_num={s4}",
        ]
        return "bomb_silo.exe", flags

    raise ValueError(f"Unknown benchmark row: {row}")


def verify_opt_parameters(
    opt_line: str,
    combo_name: str,
    expect_trace: int = 0,
) -> None:
    a, b, c, d, e = ALL_32_COMBOS[combo_name]
    nowait = 1 - b
    expected_tokens = [
        "BACK_OFF 0",
        "VAL_SIZE 8",
        f"CCBENCH_TRACE {expect_trace}",
        f"SILO_EARLY_LOCK_HOT {a}",
        f"NO_WAIT_LOCKING_IN_VALIDATION {nowait}",
        f"SILO_LOCAL_BACKOFF {c}",
        f"SILO_EARLY_VALIDATION {d}",
        f"SILO_READER_NO_WAIT {e}",
    ]
    for tok in expected_tokens:
        if f": {tok}" not in opt_line and not opt_line.endswith(tok):
            raise RuntimeError(
                f"#ShowOptParameters() mismatch for {combo_name}: missing '{tok}' in '{opt_line}'"
            )


def run_smoke_76(
    repo_root: Path,
    build_dir: Path,
    combo_name: str,
    clocks_per_us: int,
    extime_sec: int,
    local_max_threads: int,
) -> None:
    csv_paths = [
        repo_root / "workloads" / "stage2_synth_train_48.csv",
        repo_root / "workloads" / "stage2_synth_val_16.csv",
        repo_root / "workloads" / "stage2_holdout_real_12.csv",
    ]
    rows: List[Dict[str, str]] = []
    for p in csv_paths:
        with p.open() as f:
            rows.extend(list(csv.DictReader(f)))
    assert len(rows) == 76, f"Expected 76 total rows, got {len(rows)}"

    for idx, row in enumerate(rows, 1):
        wl_id = row["wl_id"]
        is_feat = (idx % 2 == 1) and (combo_name == "none")
        exe_name, flags = build_cli_args(
            row,
            clocks_per_us=clocks_per_us,
            extime_sec=extime_sec,
            record_baseline_features=is_feat,
            local_max_threads=local_max_threads,
        )
        exe_path = build_dir / "cc" / "silo" / exe_name
        proc = subprocess.run(
            [str(exe_path)] + flags,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Smoke FAILED on {wl_id} ({exe_name}, rc={proc.returncode}):\n{proc.stdout}"
            )
        out = proc.stdout
        m_opt = re.search(r"^#ShowOptParameters\(\):.*$", out, re.MULTILINE)
        if not m_opt:
            raise RuntimeError(f"Missing #ShowOptParameters() on {wl_id}")
        verify_opt_parameters(m_opt.group(0), combo_name, expect_trace=0)

        m_com = re.search(r"^commit_counts_:\s*(\d+)", out, re.MULTILINE)
        commits = int(m_com.group(1)) if m_com else 0
        if commits <= 0:
            raise RuntimeError(f"Zero total commits on {wl_id}")

        m_ep = re.search(r"^silo_final_global_epoch:\s*(\d+)", out, re.MULTILINE)
        if not m_ep or int(m_ep.group(1)) < 1:
            raise RuntimeError(f"Missing/stalled silo_final_global_epoch on {wl_id}")

        if is_feat:
            feat_lines = re.findall(r"^BASELINE_FEAT\t([a-z0-9_]+)\t(\S+)$", out, re.MULTILINE)
            if len(feat_lines) != 20:
                raise RuntimeError(f"Expected 20 BASELINE_FEAT lines on {wl_id}, got {len(feat_lines)}")
            for fname, fval in feat_lines:
                v = float(fval)
                if not math.isfinite(v):
                    raise RuntimeError(f"Non-finite feature {fname}={fval} on {wl_id}")

        if row.get("benchmark") == "bomb":
            m_l1 = re.search(
                r"Transaction type:\s*UpdateProductCostMaster\s+commits:\s*(\d+)",
                out,
            )
            if not m_l1 or int(m_l1.group(1)) <= 0:
                raise RuntimeError(
                    f"BoMB L1 (UpdateProductCostMaster) had 0 commits on {wl_id}!"
                )
            print(
                f"[SMOKE OK {idx:02d}/76] {wl_id} ({exe_name}): rc=0, commits>0, "
                f"L1_commits>0, epoch_ok (TPS intentionally suppressed)"
            )
        else:
            print(
                f"[SMOKE OK {idx:02d}/76] {wl_id} ({exe_name}): rc=0, commits>0, epoch_ok"
            )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--smoke-build-dir", type=Path, default=None)
    ap.add_argument("--combo", type=str, default="none")
    ap.add_argument("--clocks-per-us", type=int, default=2100)
    ap.add_argument("--extime", type=int, default=1)
    ap.add_argument("--local-max-threads", type=int, default=16)
    args = ap.parse_args()

    if args.smoke_build_dir is not None:
        run_smoke_76(
            repo_root=args.repo_root,
            build_dir=args.smoke_build_dir,
            combo_name=args.combo,
            clocks_per_us=args.clocks_per_us,
            extime_sec=args.extime,
            local_max_threads=args.local_max_threads,
        )
        print("[ALL 76 STAGE-2 CSV WORKLOADS PASSED CLI & LIVENESS SMOKE CHECK]")


if __name__ == "__main__":
    main()
