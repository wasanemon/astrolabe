#!/usr/bin/env python3
"""Self-test suite for Astrolabe specification-based checker (check_trace)."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CHECKER = Path(__file__).resolve().parent / "check_trace"


def write_case(base: Path, meta: str, final_db: str, threads: list[str]) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    (base / "meta.tsv").write_text(meta)
    (base / "final_db.tsv").write_text(final_db)
    for i, content in enumerate(threads):
        (base / f"thread_{i}.tsv").write_text(content)
    return base


def run_case(name: str, case_dir: Path, expect_code: int, expect_substr: str) -> None:
    proc = subprocess.run(
        [str(CHECKER), str(case_dir)],
        capture_output=True,
        text=True,
    )
    combined = proc.stdout + proc.stderr
    if proc.returncode != expect_code or expect_substr not in combined:
        print(f"[SELF-TEST FAIL] {name}")
        print(f"  expected code={expect_code}, substr={expect_substr!r}")
        print(f"  actual   code={proc.returncode}, output={combined!r}")
        sys.exit(1)
    print(f"[SELF-TEST OK] {name}: {combined.strip()}")


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="astrolabe_checker_selftest_"))
    try:
        meta2 = "tuple_num\t4\nthread_num\t2\nmax_ope\t2\n"

        # 1. Valid schedule:
        # Serial order: T101 -> T201 -> T102
        # T101 (C): W key 0 (0->1), W key 1 (0->1)
        # T999 (A): aborted attempt on thread 0 (W key 0: 1->2, aborted!)
        # T201 (C): R key 0 (1 from 101), W key 2 (0->1)
        # T102 (C): W key 0 (1 from 101 -> 2), R key 2 (1 from 201)
        c1 = write_case(
            tmp / "valid",
            meta2,
            "0\t2\t102\n1\t1\t101\n2\t1\t201\n3\t0\t0\n",
            [
                "TX\t101\tC\t2\n"
                "OP\tW\t0\t0\t0\t1\t101\n"
                "OP\tW\t1\t0\t0\t1\t101\n"
                "TX\t999\tA\t1\n"
                "OP\tW\t0\t1\t101\t2\t999\n"
                "TX\t102\tC\t2\n"
                "OP\tW\t0\t1\t101\t2\t102\n"
                "OP\tR\t2\t1\t201\t0\t0\n",
                "TX\t201\tC\t2\n"
                "OP\tR\t0\t1\t101\t0\t0\n"
                "OP\tW\t2\t0\t0\t1\t201\n",
            ],
        )
        run_case("1_valid_serializable", c1, 0, "[CHECK PASS]")

        # 2. Dirty read from aborted TX 999
        c2 = write_case(
            tmp / "dirty_aborted",
            meta2,
            "0\t1\t101\n1\t0\t0\n2\t1\t201\n3\t0\t0\n",
            [
                "TX\t101\tC\t2\n"
                "OP\tW\t0\t0\t0\t1\t101\n"
                "OP\tR\t1\t0\t0\t0\t0\n"
                "TX\t999\tA\t1\n"
                "OP\tW\t0\t1\t101\t2\t999\n",
                "TX\t201\tC\t2\n"
                "OP\tR\t0\t2\t999\t0\t0\n"
                "OP\tW\t2\t0\t0\t1\t201\n",
            ],
        )
        run_case("2_dirty_read_aborted", c2, 1, "DIRTY_READ_FROM_ABORTED_TX")

        # 3. Torn read (saw writer=101 but val=7, which 101 never wrote)
        c3 = write_case(
            tmp / "torn_read",
            meta2,
            "0\t1\t101\n1\t0\t0\n2\t1\t201\n3\t0\t0\n",
            [
                "TX\t101\tC\t2\n"
                "OP\tW\t0\t0\t0\t1\t101\n"
                "OP\tR\t1\t0\t0\t0\t0\n",
                "TX\t201\tC\t2\n"
                "OP\tR\t0\t7\t101\t0\t0\n"
                "OP\tW\t2\t0\t0\t1\t201\n",
            ],
        )
        run_case("3_torn_read", c3, 1, "TORN_READ_VALUE_MISMATCH")

        # 4. Lost update / sum mismatch (both T101 and T201 read key 0 = 0 and write 1)
        c4 = write_case(
            tmp / "lost_update",
            meta2,
            "0\t1\t201\n1\t0\t0\n2\t0\t0\n3\t0\t0\n",
            [
                "TX\t101\tC\t2\n"
                "OP\tW\t0\t0\t0\t1\t101\n"
                "OP\tR\t1\t0\t0\t0\t0\n",
                "TX\t201\tC\t2\n"
                "OP\tW\t0\t0\t0\t1\t201\n"
                "OP\tR\t2\t0\t0\t0\t0\n",
            ],
        )
        run_case("4_lost_update_sum_mismatch", c4, 1, "SUM_MISMATCH")

        # 5. Write skew (sum check passes: 1 + 1 == 2, but RW cycle T101 <-> T201!)
        c5 = write_case(
            tmp / "write_skew",
            meta2,
            "0\t1\t201\n1\t1\t101\n2\t0\t0\n3\t0\t0\n",
            [
                "TX\t101\tC\t2\n"
                "OP\tR\t0\t0\t0\t0\t0\n"
                "OP\tW\t1\t0\t0\t1\t101\n",
                "TX\t201\tC\t2\n"
                "OP\tR\t1\t0\t0\t0\t0\n"
                "OP\tW\t0\t0\t0\t1\t201\n",
            ],
        )
        run_case("5_write_skew_cycle", c5, 1, "SERIALIZABILITY_CYCLE")

        # 6. Read skew (omitted read validation! T201 reads key 0=0 before T101,
        #    and reads key 1=1 after T101; sum check passes: 1 + 1 == 2!)
        c6 = write_case(
            tmp / "read_skew",
            meta2,
            "0\t1\t101\n1\t1\t101\n2\t0\t0\n3\t0\t0\n",
            [
                "TX\t101\tC\t2\n"
                "OP\tW\t0\t0\t0\t1\t101\n"
                "OP\tW\t1\t0\t0\t1\t101\n",
                "TX\t201\tC\t2\n"
                "OP\tR\t0\t0\t0\t0\t0\n"
                "OP\tR\t1\t1\t101\t0\t0\n",
            ],
        )
        run_case("6_read_skew_cycle", c6, 1, "SERIALIZABILITY_CYCLE")

        print("[ALL 6 CHECKER SELF-TESTS PASSED]")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
