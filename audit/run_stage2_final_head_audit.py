#!/usr/bin/env python3
"""
Final-HEAD Stage 2 Correctness & Pre-Measurement Audit Runner:
1. Builds all 32 combinations ({0,1}^5) with CCBENCH_TRACE=1, BACK_OFF=0, VAL_SIZE=8 (-j 8)
2. Runs 4 multi-mechanism workloads x 32 combinations = 128 traces through checker/check_trace_multitable:
   - W1_multi_hot_random_oversub (YCSB multi_hot[random, cnt=4], threads=8, cpu_cap=4, check_plus_one=1)
   - W2_long_read_scan           (YCSB long_read_mixed[use_scan=true], threads=8, cpu_cap=8, check_plus_one=1)
   - W3_tpcc_wh1                 (TPC-C wh=1 high contention, threads=8, cpu_cap=8, check_plus_one=0 + TPC-C invariants)
   - W4_bomb_htap                (BoMB L1+S1+S2+S4+S5 HTAP mix, threads=8, cpu_cap=8, check_plus_one=0 + L1>0)
3. Builds Release CCBENCH_TRACE=0 performance binaries (`none`, `ABCDE`), verifies 0 trace/shared-backoff symbols,
   and runs the 76-row CSV CLI & liveness smoke check (suppressing holdout TPS).
"""

from __future__ import annotations

import csv
import os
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
        f"-DCCBENCH_TRACE={trace_flag}",
        f"-DCCBENCH_SILO_EARLY_LOCK_HOT={a}",
        f"-DCCBENCH_NO_WAIT_LOCKING_IN_VALIDATION={nowait}",
        f"-DCCBENCH_SILO_LOCAL_BACKOFF={c}",
        f"-DCCBENCH_SILO_EARLY_VALIDATION={d}",
        f"-DCCBENCH_SILO_READER_NO_WAIT={e}",
    ]
    run_checked(cfg_cmd, timeout=180)
    build_cmd = ["cmake", "--build", str(build_dir), "--target"] + targets + ["-j", "8"]
    run_checked(build_cmd, timeout=300)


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

    # Ensure checker is compiled up-to-date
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

    tsv_path = OUT_DIR / "final_head_128traces.tsv"
    combo_order = list(s2cli.TRAIN_24_NAMES) + list(s2cli.HOLDOUT_8_NAMES)
    assert len(combo_order) == 32

    workloads = [
        (
            "W1_multi_hot_random_oversub",
            "ycsb_silo.exe",
            1,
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
            1,
            [
                "-clocks_per_us=2100", "-extime=1", "-thread_num=8", "-cpu_cap=8",
                "-record_baseline_features=false",
                "-ycsb_workload_mode=long_read_mixed", "-ycsb_tuple_num=10000",
                "-ycsb_long_tx_pct=30", "-ycsb_long_ops=32", "-ycsb_short_ops=4",
                "-ycsb_hot_window=16", "-ycsb_use_scan=true",
            ],
        ),
        (
            "W3_tpcc_wh1",
            "tpcc_silo.exe",
            0,
            [
                "-clocks_per_us=2100", "-extime=1", "-thread_num=8", "-cpu_cap=8",
                "-record_baseline_features=false",
                "-tpcc_num_wh=1",
            ],
        ),
        (
            "W4_bomb_htap",
            "bomb_silo.exe",
            0,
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

    t0 = time.monotonic()
    with tsv_path.open("w", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow([
            "ccbench_sha", "combo", "flag_A", "flag_B", "flag_C", "flag_D", "flag_E",
            "workload", "commits", "aborts", "wait_timeout_aborts",
            "early_val_checks", "early_val_aborts", "final_epoch",
            "checker_status", "checker_summary",
        ])

        for idx, combo in enumerate(combo_order, 1):
            bdir = work_root / f"build_{combo}"
            cmake_build(
                bdir,
                combo,
                trace_flag=1,
                targets=["ycsb_silo.exe", "tpcc_silo.exe", "bomb_silo.exe"],
            )
            a, b, c, d, e = s2cli.ALL_32_COMBOS[combo]

            for wname, exe_name, check_plus_one, flags in workloads:
                tdir = work_root / f"trace_{combo}_{wname}"
                tdir.mkdir(parents=True, exist_ok=True)
                exe_path = bdir / "cc" / "silo" / exe_name
                run_out = run_checked([str(exe_path)] + flags + [f"-trace_dir={tdir}"], timeout=120)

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

                if commits <= 0:
                    raise RuntimeError(f"Zero commits on {combo} / {wname}")
                if d == 1 and wname == "W2_long_read_scan" and ev_c <= 0:
                    raise RuntimeError(
                        f"Expected silo_early_val_checks > 0 for D=1 inside scan on {combo} / {wname}!"
                    )
                if d == 0 and (ev_c != 0 or ev_a != 0):
                    raise RuntimeError(
                        f"Unexpected early_val counts ({ev_c}, {ev_a}) when D=0 on {combo}!"
                    )
                if wname == "W4_bomb_htap":
                    m_l1 = re.search(
                        r"Transaction type:\s*UpdateProductCostMaster\s+commits:\s*(\d+)",
                        run_out,
                    )
                    if not m_l1 or int(m_l1.group(1)) <= 0:
                        raise RuntimeError(f"Zero BoMB L1 commits on {combo}!")

                chk_out = run_checked([str(CHECKER_BIN), str(tdir)], timeout=120).strip()
                if "[OK]" not in chk_out:
                    raise RuntimeError(f"Checker failed on {combo} / {wname}: {chk_out}")

                writer.writerow([
                    ccbench_sha, combo, a, b, c, d, e,
                    wname, commits, aborts, w_to, ev_c, ev_a, f_ep,
                    "NO_VIOLATION_FOUND", chk_out.splitlines()[-1],
                ])
                f.flush()
                shutil.rmtree(tdir)

            shutil.rmtree(bdir)
            dt = time.monotonic() - t0
            print(f"[{idx:02d}/32] {combo:5s}: 4/4 multi-mechanism traces passed ({dt:.1f}s)", flush=True)

    # Build CCBENCH_TRACE=0 performance binaries for `none` and `ABCDE`, audit symbols, and run 76-row smoke
    for perf_combo in ("none", "ABCDE"):
        pdir = work_root / f"perf_{perf_combo}"
        cmake_build(
            pdir,
            perf_combo,
            trace_flag=0,
            targets=["ycsb_silo.exe", "tpcc_silo.exe", "bomb_silo.exe"],
        )
        for exe in ("ycsb_silo.exe", "tpcc_silo.exe", "bomb_silo.exe"):
            nm_out = run_checked(["nm", "-C", str(pdir / "cc" / "silo" / exe)])
            for bad in ("SiloTrace", "traceCommittedWrite", "YcsbTrace", "Backoff::backoff("):
                if bad in nm_out:
                    raise RuntimeError(f"Forbidden symbol {bad} in Release {perf_combo}/{exe}!")

    s2cli.run_smoke_76(
        repo_root=REPO_ROOT,
        build_dir=work_root / "perf_none",
        combo_name="none",
        clocks_per_us=2100,
        extime_sec=1,
        local_max_threads=12,
    )
    shutil.rmtree(work_root)
    print(f"[FINAL-HEAD 128-TRACE + 76-ROW SMOKE AUDIT COMPLETED CLEANLY @ {ccbench_sha}]", flush=True)


if __name__ == "__main__":
    main()
