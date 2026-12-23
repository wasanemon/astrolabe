#!/usr/bin/env python3
"""Unit tests for checker/check_trace_multitable (positive + negative controls)."""

import subprocess
import sys
import tempfile
from pathlib import Path

CHECKER = Path(__file__).resolve().parent / "check_trace_multitable"


def write_case(root: Path, meta: str, init_db: str, threads: list[str], final_db: str, tpcc_inv: str | None = None):
    (root / "meta.tsv").write_text(meta)
    (root / "init_db.tsv").write_text(init_db)
    for idx, content in enumerate(threads):
        (root / f"thread_{idx}.tsv").write_text(content)
    (root / "final_db.tsv").write_text(final_db)
    if tpcc_inv is not None:
        (root / "tpcc_invariants.tsv").write_text(tpcc_inv)


def run_case(name: str, expected_rc: int, expected_substr: str, setup_fn):
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        setup_fn(d)
        proc = subprocess.run([str(CHECKER), str(d)], capture_output=True, text=True)
        combined = proc.stdout + proc.stderr
        if proc.returncode != expected_rc or expected_substr not in combined:
            print(f"[FAIL] {name}: expected rc={expected_rc} substr={expected_substr!r}, got rc={proc.returncode}\n{combined}", file=sys.stderr)
            sys.exit(1)
        print(f"[PASS] {name}: rc={proc.returncode} ({expected_substr})")


def main():
    # 1. Valid multi-table read/update/insert/delete + range scan + aborted tx
    def case_valid(d: Path):
        write_case(
            d,
            meta="format\ttrace_v2\nworkload\tbomb\nthread_num\t2\ncheck_plus_one\t0\n",
            init_db="0\t0000000000000001\t10\n0\t0000000000000003\t30\n1\t0000000000000009\t5\n",
            threads=[
                # Thread 0: tx 101 scans storage 0 [01..05) seeing 01 and 03 (before tx 202 inserts 02!), updates storage 1 key 09
                "TX\t101\tC\t4\n"
                "SCAN\t0\t0000000000000001\t0\t0000000000000005\t1\t-1\t0000000000000001,0000000000000003\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t10\t0\n"
                "OP\tR\t0\t0000000000000003\t0\t0\t0\t30\t0\n"
                "OP\tU\t1\t0000000000000009\t0\t0\t1\t5\t6\n"
                # Aborted tx 102
                "TX\t102\tA\t1\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t10\t0\n",
                # Thread 1: tx 202 reads updated storage 1 key 09 from 101, inserts storage 0 key 02, deletes storage 0 key 03
                "TX\t202\tC\t3\n"
                "OP\tR\t1\t0000000000000009\t101\t1\t0\t6\t0\n"
                "OP\tI\t0\t0000000000000002\t0\t0\t1\t0\t20\n"
                "OP\tD\t0\t0000000000000003\t0\t0\t1\t30\t0\n",
            ],
            final_db=(
                "0\t0000000000000001\t0\t0\t10\n"
                "0\t0000000000000002\t202\t1\t20\n"
                "1\t0000000000000009\t101\t1\t6\n"
            ),
        )

    run_case("valid_multitable_scan_insert_delete", 0, "[OK]", case_valid)

    # 2. Negative control: Range-scan phantom cycle!
    # tx 101 reads key 09 written by tx 202 (202 ->WR 101), AND scans [01..05)
    # MISSING key 02 that tx 202 inserted (101 ->PHANTOM_RW 202) => CYCLE!
    def case_phantom_cycle(d: Path):
        write_case(
            d,
            meta="format\ttrace_v2\nworkload\tbomb\nthread_num\t2\ncheck_plus_one\t0\n",
            init_db="0\t0000000000000001\t10\n1\t0000000000000009\t5\n",
            threads=[
                "TX\t101\tC\t3\n"
                "OP\tR\t1\t0000000000000009\t202\t1\t0\t6\t0\n"
                "SCAN\t0\t0000000000000001\t0\t0000000000000005\t1\t-1\t0000000000000001\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t10\t0\n",
                "TX\t202\tC\t2\n"
                "OP\tI\t0\t0000000000000002\t0\t0\t1\t0\t20\n"
                "OP\tU\t1\t0000000000000009\t0\t0\t1\t5\t6\n",
            ],
            final_db=(
                "0\t0000000000000001\t0\t0\t10\n"
                "0\t0000000000000002\t202\t1\t20\n"
                "1\t0000000000000009\t202\t1\t6\n"
            ),
        )

    run_case("detect_range_scan_phantom_cycle", 1, "PHANTOM_RW", case_phantom_cycle)

    # 3. Negative control: Write skew / RW anti-dependency cycle across two tables
    def case_write_skew(d: Path):
        write_case(
            d,
            meta="format\ttrace_v2\nworkload\tycsb\nthread_num\t2\ncheck_plus_one\t0\n",
            init_db="0\t0000000000000001\t0\n1\t0000000000000002\t0\n",
            threads=[
                "TX\t101\tC\t2\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t0\t0\n"
                "OP\tU\t1\t0000000000000002\t0\t0\t1\t0\t1\n",
                "TX\t202\tC\t2\n"
                "OP\tR\t1\t0000000000000002\t0\t0\t0\t0\t0\n"
                "OP\tU\t0\t0000000000000001\t0\t0\t1\t0\t1\n",
            ],
            final_db=(
                "0\t0000000000000001\t202\t1\t1\n"
                "1\t0000000000000002\t101\t1\t1\n"
            ),
        )

    run_case("detect_multitable_write_skew_cycle", 1, "DSG_CYCLE", case_write_skew)

    # 4. Negative control: Lost update (omitted read validation)
    def case_lost_update(d: Path):
        write_case(
            d,
            meta="format\ttrace_v2\nworkload\tycsb\nthread_num\t2\ncheck_plus_one\t1\n",
            init_db="0\t0000000000000001\t0\n",
            threads=[
                "TX\t101\tC\t2\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t0\t0\n"
                "OP\tU\t0\t0000000000000001\t0\t0\t1\t0\t1\n",
                "TX\t202\tC\t2\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t0\t0\n"
                "OP\tU\t0\t0000000000000001\t101\t1\t2\t0\t1\n",
            ],
            final_db="0\t0000000000000001\t202\t2\t1\n",
        )

    run_case("detect_lost_update_read_mismatch", 1, "LOST_UPDATE_READ_MISMATCH", case_lost_update)

    # 5. Negative control: TPC-C OrderLine count / W_YTD mismatch
    def case_tpcc_invariant_violation(d: Path):
        write_case(
            d,
            meta="format\ttrace_v2\nworkload\ttpcc\nthread_num\t1\ncheck_plus_one\t0\n",
            init_db="0\t0000000000000001\t0\n",
            threads=["TX\t101\tC\t1\nOP\tR\t0\t0000000000000001\t0\t0\t0\t0\t0\n"],
            final_db="0\t0000000000000001\t0\t0\t0\n",
            tpcc_inv=(
                "WAREHOUSE\t1\t30000000\t30000000\n"
                "DISTRICT\t1\t1\t3001\t3000\t900\t900\t2101\t3000\t30000\t27000\n"
            ),
        )

    run_case("detect_tpcc_orderline_invariant_mismatch", 1, "TPCC_ORDERLINE_COUNT_MISMATCH", case_tpcc_invariant_violation)

    print("[ALL SELF-TESTS PASSED]")


if __name__ == "__main__":
    main()
