#!/usr/bin/env python3
"""Unit tests for checker/check_trace_multitable (positive + 7 negative controls)."""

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
                "TX\t101\tC\t4\n"
                "SCAN\t0\t0000000000000001\t0\t0000000000000005\t1\t-1\t0000000000000001,0000000000000003\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t10\t0\n"
                "OP\tR\t0\t0000000000000003\t0\t0\t0\t30\t0\n"
                "OP\tU\t1\t0000000000000009\t0\t0\t1\t5\t6\n"
                "TX\t102\tA\t1\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t10\t0\n",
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

    # 2. Negative control: Range-scan phantom cycle (unique insert)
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

    # 3. Negative control: Insert-then-Delete phantom cycle (Astra 6.1 scenario:
    # T1 inserts X and updates Y; T2 reads T1's Y, updates Z, and scans missing X;
    # T3 reads T2's Z and deletes X => T1 -> T2 -> T3, yet T2 missed X!)
    def case_insert_delete_phantom(d: Path):
        write_case(
            d,
            meta="format\ttrace_v2\nworkload\ttpcc\nthread_num\t3\ncheck_plus_one\t0\n",
            init_db="0\t0000000000000001\t0\n1\t0000000000000009\t0\n1\t000000000000000a\t0\n",
            threads=[
                "TX\t101\tC\t2\n"
                "OP\tI\t0\t0000000000000002\t0\t0\t1\t0\t0\n"
                "OP\tU\t1\t0000000000000009\t0\t0\t1\t0\t1\n",
                "TX\t202\tC\t4\n"
                "OP\tR\t1\t0000000000000009\t101\t1\t0\t1\t0\n"
                "SCAN\t0\t0000000000000001\t0\t0000000000000005\t1\t-1\t0000000000000001\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t0\t0\n"
                "OP\tU\t1\t000000000000000a\t0\t0\t1\t0\t1\n",
                "TX\t303\tC\t2\n"
                "OP\tR\t1\t000000000000000a\t202\t1\t0\t1\t0\n"
                "OP\tD\t0\t0000000000000002\t101\t1\t2\t0\t0\n",
            ],
            final_db=(
                "0\t0000000000000001\t0\t0\t0\n"
                "1\t0000000000000009\t101\t1\t1\n"
                "1\t000000000000000a\t202\t1\t1\n"
            ),
            tpcc_inv=(
                "WAREHOUSE\t1\t30000000\t30000000\n"
                "DISTRICT\t1\t1\t3001\t3000\t900\t900\t2101\t3000\t30000\t30000\n"
            ),
        )

    run_case("detect_insert_then_delete_phantom_cycle", 1, "PHANTOM_WR", case_insert_delete_phantom)

    # 4. Negative control: Reading a deleted tombstone version (Astra 6.2)
    def case_read_deleted(d: Path):
        write_case(
            d,
            meta="format\ttrace_v2\nworkload\tbomb\nthread_num\t2\ncheck_plus_one\t0\n",
            init_db="0\t0000000000000001\t10\n",
            threads=[
                "TX\t101\tC\t1\nOP\tD\t0\t0000000000000001\t0\t0\t1\t10\t0\n",
                "TX\t202\tC\t1\nOP\tR\t0\t0000000000000001\t101\t1\t0\t10\t0\n",
            ],
            final_db="",
        )

    run_case("detect_read_deleted_version", 1, "READ_DELETED_VERSION", case_read_deleted)

    # 5. Negative control: Torn/corrupted read_val in check_plus_one workload (Astra 6.3)
    def case_corrupted_read_val(d: Path):
        write_case(
            d,
            meta="format\ttrace_v2\nworkload\tycsb\nthread_num\t2\ncheck_plus_one\t1\n",
            init_db="0\t0000000000000001\t0\n",
            threads=[
                "TX\t101\tC\t2\n"
                "OP\tR\t0\t0000000000000001\t0\t0\t0\t0\t0\n"
                "OP\tU\t0\t0000000000000001\t0\t0\t1\t0\t1\n",
                "TX\t202\tC\t1\n"
                "OP\tR\t0\t0000000000000001\t101\t1\t0\t999\t0\n",
            ],
            final_db="0\t0000000000000001\t101\t1\t1\n",
        )

    run_case("detect_corrupted_read_value", 1, "READ_VALUE_MISMATCH", case_corrupted_read_val)

    # 6. Negative control: Multi-table write skew cycle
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

    # 7. Negative control: Lost update (omitted read validation)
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

    # 8. Negative control: TPC-C OrderLine count mismatch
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

    # 9. Negative control: Multi-interval Insert -> Scan-miss -> Delete -> Re-insert phantom cycle
    def case_multi_interval_phantom(d: Path):
        # T101 inserts key 02 and updates key 01 (v1)
        # T202 reads key 01 from T101, scans [01..03] missing key 02, updates key 03 (v1)
        # T303 reads key 03 from T202 and deletes key 02 (v2)
        # T404 re-inserts key 02 (v3) -> key 02 has 2 life intervals!
        write_case(
            d,
            meta="format\ttrace_v2\nworkload\tycsb\nthread_num\t4\ncheck_plus_one\t0\n",
            init_db="0\t0000000000000001\t0\n0\t0000000000000003\t0\n",
            threads=[
                "TX\t101\tC\t2\n"
                "OP\tI\t0\t0000000000000002\t0\t0\t1\t0\t10\n"
                "OP\tU\t0\t0000000000000001\t0\t0\t1\t0\t1\n",
                "TX\t202\tC\t4\n"
                "OP\tR\t0\t0000000000000001\t101\t1\t0\t1\t0\n"
                "SCAN\t0\t0000000000000001\t0\t0000000000000003\t0\t-1\t0000000000000001,0000000000000003\n"
                "OP\tR\t0\t0000000000000003\t0\t0\t0\t0\t0\n"
                "OP\tU\t0\t0000000000000003\t0\t0\t1\t0\t2\n",
                "TX\t303\tC\t2\n"
                "OP\tR\t0\t0000000000000003\t202\t1\t0\t2\t0\n"
                "OP\tD\t0\t0000000000000002\t101\t1\t2\t10\t0\n",
                "TX\t404\tC\t1\n"
                "OP\tI\t0\t0000000000000002\t303\t2\t3\t0\t20\n",
            ],
            final_db=(
                "0\t0000000000000001\t101\t1\t1\n"
                "0\t0000000000000002\t404\t3\t20\n"
                "0\t0000000000000003\t202\t1\t2\n"
            ),
        )

    run_case("detect_multi_interval_reinsert_phantom_cycle", 1, "PHANTOM_WR", case_multi_interval_phantom)

    print("[ALL 9 SELF-TESTS PASSED]")


if __name__ == "__main__":
    main()
