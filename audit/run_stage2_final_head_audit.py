#!/usr/bin/env python3
"""
Final-HEAD Stage 2 Correctness & Pre-Measurement Audit Runner:
1. Builds all 32 combinations ({0,1}^5) with CCBENCH_TRACE=1, BACK_OFF=0, VAL_SIZE=8
   using 4 parallel combo workers x `-j 4` (bounded 16 cores on 48-core cygnus).
2. Runs 4 multi-mechanism workloads x 32 combinations = 128 traces through checker/check_trace_multitable:
   - W1_multi_hot_random_oversub (YCSB multi_hot[random, cnt=4], threads=8, cpu_cap=4)
   - W2_long_read_scan           (YCSB long_read_mixed[use_scan=true, long_ops=64], threads=8, cpu_cap=8)
   - W3_tpcc_wh1                 (TPC-C wh=1 high contention, threads=8, cpu_cap=8 + TPC-C invariants)
   - W4_bomb_htap                (BoMB L1+S1+S2+S4 HTAP mix, threads=8, cpu_cap=8 + L1>0)
3. Builds Release CCBENCH_TRACE=0 performance binaries for all 24 Phase A training combinations,
   verifies 0 trace/shared-backoff symbols on all 24 binaries + full 3-benchmark `none`/`ABCDE`,
   runs the 76-row CSV CLI & 20-feature finiteness smoke check (suppressing holdout TPS),
   and runs the 48 x 24 = 1,152 Phase A cell local smoke grid (1s, threads<=12) verifying zero crashes/hangs.
"""

from __future__ import annotations

import concurrent.futures
import csv
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CCBENCH_DIR = REPO_ROOT / "ccbench"
DEPS_SRC = REPO_ROOT / ".deps_src"
CHECKER_BIN = REPO_ROOT / "checker" / "check_trace_multitable"
OUT_DIR = REPO_ROOT / "results" / "stage2_32combos_audit"

sys.path.insert(0, str(REPO_ROOT / "scripts"))
import stage2_workload_cli as s2cli

PARALLEL_WORKERS = 4
JOBS_PER_WORKER = 4


def run_checked(cmd: list[str], cwd: Path | None = None, timeout: int = 300) -> str:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed (rc={proc.returncode}): {' '.join(cmd)}\nOutput:\n{proc.stdout}"
        )
    return proc.stdout


def cmake_build(
    build_dir: Path,
    combo_name: str,
    trace_flag: int,
    targets: list[str],
    j_level: int = JOBS_PER_WORKER,
) -> None:
    a, b, c, d, e = s2cli.ALL_32_COMBOS[combo_name]
    nowait = 1 - b
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)
    cfg_cmd = [
        "cmake",
        "-S", str(CCBENCH_DIR),
        "-B", str(build_dir),
        "-DCMAKE_BUILD_TYPE=Release",
        "-DENABLE_SANITIZER=OFF",
        "-DCCBENCH_CCACHE=OFF",
        f"-DFETCHCONTENT_SOURCE_DIR_GOOGLETEST={DEPS_SRC / 'googletest'}",
        f"-DFETCHCONTENT_SOURCE_DIR_MASSTREE={DEPS_SRC / 'masstree_cygnus'}",
        f"-DFETCHCONTENT_SOURCE_DIR_MIMALLOC={DEPS_SRC / 'mimalloc'}",
        "-DCCBENCH_VAL_SIZE=8",
        "-DCCBENCH_BACK_OFF=0",
        "-DCCBENCH_NO_WAIT_OF_TICTOC=0",
        f"-DCCBENCH_TRACE={trace_flag}",
        f"-DCCBENCH_SILO_EARLY_LOCK_HOT={a}",
        f"-DCCBENCH_NO_WAIT_LOCKING_IN_VALIDATION={nowait}",
        f"-DCCBENCH_SILO_LOCAL_BACKOFF={c}",
        f"-DCCBENCH_SILO_EARLY_VALIDATION={d}",
        f"-DCCBENCH_SILO_READER_NO_WAIT={e}",
    ]
    run_checked(cfg_cmd, timeout=180)
    build_cmd = ["cmake", "--build", str(build_dir), "--target"] + targets + ["-j", str(j_level)]
    run_checked(build_cmd, timeout=300)


WORKLOADS_4 = [
    (
        "W1_multi_hot_random_oversub",
        "ycsb_silo.exe",
        [
            "-clocks_per_us=2100", "-extime=1", "-thread_num=8", "-cpu_cap=4",
            "-record_baseline_features=false",
            "-ycsb_workload_mode=multi_hot", "-ycsb_tuple_num=10000",
            "-ycsb_max_ope=16", "-ycsb_hot_num=8", "-ycsb_hot_pos=head",
            "-ycsb_hot_ronly_ratio=25", "-ycsb_multi_hot_cnt=4",
            "-ycsb_multi_hot_order=random",
        ],
    ),
    (
        "W2_long_read_scan",
        "ycsb_silo.exe",
        [
            "-clocks_per_us=2100", "-extime=1", "-thread_num=8", "-cpu_cap=8",
            "-record_baseline_features=false",
            "-ycsb_workload_mode=long_read_mixed", "-ycsb_tuple_num=10000",
            "-ycsb_long_tx_pct=30", "-ycsb_long_ops=64", "-ycsb_short_ops=4",
            "-ycsb_hot_window=16", "-ycsb_use_scan=true",
        ],
    ),
    (
        "W3_tpcc_wh1",
        "tpcc_silo.exe",
        [
            "-clocks_per_us=2100", "-extime=1", "-thread_num=8", "-cpu_cap=8",
            "-record_baseline_features=false",
            "-tpcc_num_wh=1",
        ],
    ),
    (
        "W4_bomb_htap",
        "bomb_silo.exe",
        [
            "-clocks_per_us=2100", "-extime=1", "-thread_num=8", "-cpu_cap=8",
            "-record_baseline_features=false",
            "-bomb_mixed_mode=false", "-bomb_rate_control=false", "-bomb_interactive_ms=0",
            "-bomb_factory_size=4", "-bomb_product_size=64", "-bomb_work_size=512",
            "-bomb_material_size=1024", "-bomb_base_product_size_per_factory=1",
            "-bomb_mc_update_size=4",
            "-bomb_l1_thread_num=1", "-bomb_s1_thread_num=4", "-bomb_s2_thread_num=2",
            "-bomb_s3_thread_num=0", "-bomb_s4_thread_num=1",
        ],
    ),
]


def audit_one_trace_combo(
    work_root: Path,
    ccbench_sha: str,
    combo: str,
    cpuset_pool: queue.Queue[str],
) -> list[list]:
    cpuset_str = cpuset_pool.get()
    try:
        return _audit_one_trace_combo_impl(work_root, ccbench_sha, combo, cpuset_str)
    finally:
        cpuset_pool.put(cpuset_str)


def _audit_one_trace_combo_impl(
    work_root: Path,
    ccbench_sha: str,
    combo: str,
    cpuset_str: str,
) -> list[list]:
    bdir = work_root / f"build_trace_{combo}"
    cmake_build(
        bdir,
        combo,
        trace_flag=1,
        targets=["ycsb_silo.exe", "tpcc_silo.exe", "bomb_silo.exe"],
        j_level=JOBS_PER_WORKER,
    )
    a, b, c, d, e = s2cli.ALL_32_COMBOS[combo]
    rows_out = []

    for wname, exe_name, flags in WORKLOADS_4:
        tdir = work_root / f"trace_{combo}_{wname}"
        tdir.mkdir(parents=True, exist_ok=True)
        exe_path = bdir / "cc" / "silo" / exe_name
        run_out = run_checked(
            ["taskset", "-c", cpuset_str, str(exe_path)] + flags + [f"-trace_dir={tdir}"],
            timeout=120,
        )

        m_opt = re.search(r"^#ShowOptParameters\(\):.*$", run_out, re.MULTILINE)
        if not m_opt:
            raise RuntimeError(f"Missing #ShowOptParameters() on {combo} / {wname}")
        s2cli.verify_opt_parameters(m_opt.group(0), combo, expect_trace=1)

        commits = int(re.search(r"^commit_counts_:\s*(\d+)", run_out, re.MULTILINE).group(1))
        aborts = int(re.search(r"^abort_counts_:\s*(\d+)", run_out, re.MULTILINE).group(1))
        w_to = int(re.search(r"^silo_wait_timeout_aborts:\s*(\d+)", run_out, re.MULTILINE).group(1))
        ev_c = int(re.search(r"^silo_early_val_checks:\s*(\d+)", run_out, re.MULTILINE).group(1))
        ev_a = int(re.search(r"^silo_early_val_aborts:\s*(\d+)", run_out, re.MULTILINE).group(1))
        f_ep = int(re.search(r"^silo_final_global_epoch:\s*(\d+)", run_out, re.MULTILINE).group(1))

        if f_ep < 2:
            raise RuntimeError(f"Epoch failed to advance ({f_ep} < 2) on {combo} / {wname}")
        if commits <= 0:
            raise RuntimeError(f"Zero commits on {combo} / {wname}")
        if d == 1 and wname == "W2_long_read_scan" and ev_c <= 0:
            raise RuntimeError(f"Expected silo_early_val_checks > 0 for D=1 inside scan on {combo}!")
        if d == 0 and (ev_c != 0 or ev_a != 0):
            raise RuntimeError(f"Unexpected early_val counts ({ev_c}, {ev_a}) when D=0 on {combo}!")
        if wname == "W4_bomb_htap":
            m_l1 = re.search(
                r"Transaction type:\s*UpdateProductCostMaster\s+commits:\s*(\d+)",
                run_out,
            )
            if not m_l1 or int(m_l1.group(1)) <= 0:
                raise RuntimeError(f"Zero BoMB L1 commits on {combo}!")

        chk_out = run_checked([str(CHECKER_BIN), str(tdir)], timeout=300).strip()
        if "[OK]" not in chk_out:
            raise RuntimeError(f"Checker failed on {combo} / {wname}: {chk_out}")

        rows_out.append([
            ccbench_sha, combo, a, b, c, d, e,
            wname, commits, aborts, w_to, ev_c, ev_a, f_ep,
            "NO_VIOLATION_FOUND", chk_out.splitlines()[-1],
        ])
        shutil.rmtree(tdir)

    shutil.rmtree(bdir)
    return rows_out


def build_perf_combo(work_root: Path, combo: str) -> Path:
    pdir = work_root / f"perf_{combo}"
    targets = ["ycsb_silo.exe", "tpcc_silo.exe", "bomb_silo.exe"] if combo in ("none", "ABCDE") else ["ycsb_silo.exe"]
    cmake_build(pdir, combo, trace_flag=0, targets=targets, j_level=JOBS_PER_WORKER)
    for exe in targets:
        nm_out = run_checked(["nm", "-C", str(pdir / "cc" / "silo" / exe)])
        for bad in ("SiloTrace", "traceCommittedWrite", "YcsbTrace", "Backoff::backoff("):
            if bad in nm_out:
                raise RuntimeError(f"Forbidden symbol {bad} in Release {combo}/{exe}!")
    return pdir


def run_one_phase_a_workload_24(
    work_root: Path,
    ccbench_sha: str,
    row: dict[str, str],
    cpuset_pool: queue.Queue[str],
) -> list[list]:
    cpuset_str = cpuset_pool.get()
    try:
        return _run_one_phase_a_workload_24_impl(work_root, ccbench_sha, row, cpuset_str)
    finally:
        cpuset_pool.put(cpuset_str)


def _run_one_phase_a_workload_24_impl(
    work_root: Path,
    ccbench_sha: str,
    row: dict[str, str],
    cpuset_str: str,
) -> list[list]:
    wl_id = row["wl_id"]
    fam = row["family"]
    _, flags = s2cli.build_cli_args(
        row,
        clocks_per_us=2100,
        extime_sec=1,
        record_baseline_features=False,
        local_max_threads=12,
    )
    # Use smaller 100k tuple cap for local 1s 1,152-cell hang/livelock smoke on cygnus
    flags = [
        "-ycsb_tuple_num=100000" if fl.startswith("-ycsb_tuple_num=1000000") else fl
        for fl in flags
    ]
    out_rows = []
    for combo in s2cli.TRAIN_24_NAMES:
        exe_path = work_root / f"perf_{combo}" / "cc" / "silo" / "ycsb_silo.exe"
        run_out = run_checked(["taskset", "-c", cpuset_str, str(exe_path)] + flags, timeout=60)
        m_opt = re.search(r"^#ShowOptParameters\(\):.*$", run_out, re.MULTILINE)
        if not m_opt:
            raise RuntimeError(f"Missing #ShowOptParameters() on {wl_id}/{combo}")
        s2cli.verify_opt_parameters(m_opt.group(0), combo, expect_trace=0)
        commits = int(re.search(r"^commit_counts_:\s*(\d+)", run_out, re.MULTILINE).group(1))
        aborts = int(re.search(r"^abort_counts_:\s*(\d+)", run_out, re.MULTILINE).group(1))
        f_ep = int(re.search(r"^silo_final_global_epoch:\s*(\d+)", run_out, re.MULTILINE).group(1))
        if f_ep < 2:
            raise RuntimeError(f"Epoch stalled ({f_ep} < 2) on {wl_id}/{combo}")
        if combo == "none" and commits <= 0:
            raise RuntimeError(f"Zero commits on none for {wl_id}")
        if commits <= 0 and aborts <= 0:
            raise RuntimeError(f"Complete stall (0 commits, 0 aborts) on {wl_id}/{combo}")
        out_rows.append([ccbench_sha, wl_id, fam, combo, commits, aborts, f_ep])
    return out_rows


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ccbench_sha = run_checked(["git", "-C", str(CCBENCH_DIR), "rev-parse", "HEAD"]).strip()
    ccbench_branch = run_checked(["git", "-C", str(CCBENCH_DIR), "branch", "--show-current"]).strip()
    ccbench_dirty = run_checked(["git", "-C", str(CCBENCH_DIR), "status", "--porcelain"]).strip()
    if ccbench_branch != "astrolabe-main" or ccbench_dirty:
        raise RuntimeError(
            f"ccbench must be clean on astrolabe-main before final-HEAD audit! "
            f"branch={ccbench_branch}, dirty={ccbench_dirty}"
        )

    run_checked([
        "g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
        str(REPO_ROOT / "checker" / "check_trace_multitable.cc"),
        "-o", str(CHECKER_BIN),
    ])
    run_checked(["python3", str(REPO_ROOT / "checker" / "self_test_multitable.py")])

    work_root = Path("/tmp/astrolabe_s2_final_head_audit")
    if work_root.exists():
        shutil.rmtree(work_root)
    work_root.mkdir(parents=True, exist_ok=True)

    combo_order = list(s2cli.TRAIN_24_NAMES) + list(s2cli.HOLDOUT_8_NAMES)
    assert len(combo_order) == 32

    cpuset_pool: queue.Queue[str] = queue.Queue()
    for cs in ("0-11", "12-23", "24-35", "36-47"):
        cpuset_pool.put(cs)
    t0 = time.monotonic()
    results_by_combo: dict[str, list[list]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as pool:
        fut_to_combo = {
            pool.submit(
                audit_one_trace_combo,
                work_root,
                ccbench_sha,
                combo,
                cpuset_pool,
            ): combo
            for combo in combo_order
        }
        done_cnt = 0
        for fut in concurrent.futures.as_completed(fut_to_combo):
            combo = fut_to_combo[fut]
            res = fut.result()
            results_by_combo[combo] = res
            done_cnt += 1
            dt = time.monotonic() - t0
            print(f"[TRACE {done_cnt:02d}/32] {combo:5s}: 4/4 multi-mechanism traces passed ({dt:.1f}s)", flush=True)

    tsv_path = OUT_DIR / "final_head_128traces.tsv"
    with tsv_path.open("w", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow([
            "ccbench_sha", "combo", "flag_A", "flag_B", "flag_C", "flag_D", "flag_E",
            "workload", "commits", "aborts", "wait_timeout_aborts",
            "early_val_checks", "early_val_aborts", "final_epoch",
            "checker_status", "checker_summary",
        ])
        for combo in combo_order:
            for row in results_by_combo[combo]:
                writer.writerow(row)

    print("=== Building all 24 Phase A Release binaries (CCBENCH_TRACE=0) & auditing symbols ===", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as pool:
        futs = [pool.submit(build_perf_combo, work_root, c) for c in s2cli.TRAIN_24_NAMES]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()

    print("=== Running 76-row CSV CLI & 20-feature finiteness smoke check ===", flush=True)
    s2cli.run_smoke_76(
        repo_root=REPO_ROOT,
        build_dir=work_root / "perf_none",
        combo_name="none",
        clocks_per_us=2100,
        extime_sec=1,
        local_max_threads=12,
    )

    print("=== Running 48 x 24 = 1,152 Phase A cell hang/livelock smoke grid (MF-4) ===", flush=True)
    train_rows = list(csv.DictReader((REPO_ROOT / "workloads" / "stage2_synth_train_48.csv").open()))
    assert len(train_rows) == 48
    grid_by_wl: dict[str, list[list]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as pool:
        fut_to_wl = {
            pool.submit(
                run_one_phase_a_workload_24,
                work_root,
                ccbench_sha,
                r,
                cpuset_pool,
            ): r["wl_id"]
            for r in train_rows
        }
        done_wl = 0
        for fut in concurrent.futures.as_completed(fut_to_wl):
            wl_id = fut_to_wl[fut]
            grid_by_wl[wl_id] = fut.result()
            done_wl += 1
            if done_wl % 8 == 0 or done_wl == 48:
                dt = time.monotonic() - t0
                print(f"[GRID {done_wl:02d}/48] {wl_id} x 24 combos passed ({dt:.1f}s)", flush=True)

    grid_tsv = OUT_DIR / "phase_a_48x24_smoke.tsv"
    zero_commit_cells = 0
    with grid_tsv.open("w", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(["ccbench_sha", "wl_id", "family", "combo", "commits", "aborts", "final_epoch"])
        for r in train_rows:
            for row_out in grid_by_wl[r["wl_id"]]:
                if row_out[4] == 0:
                    zero_commit_cells += 1
                writer.writerow(row_out)

    shutil.rmtree(work_root)
    tot_s = time.monotonic() - t0
    print(
        f"[FINAL-HEAD 128-TRACE + 76-ROW + 1152-CELL PHASE-A GRID AUDIT COMPLETED CLEANLY "
        f"@ {ccbench_sha} in {tot_s:.1f}s (zero_commit_livelock_cells={zero_commit_cells})]",
        flush=True,
    )


if __name__ == "__main__":
    main()
