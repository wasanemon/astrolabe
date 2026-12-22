# 手順10 確認報告書（測定なし・証拠ファイル一覧）

## 1. 手順2〜5の監査記録と検査結果（壊した版の検出証拠を含む）

すべてのパッチと再実行ログを本ディレクトリ（`results/step10_audit/`）に恒久保存した：

- **Git 履歴一覧**: `git_history.txt`
  - 上流無改造 `master`: `1facfbce71ec57ee5efa4164b46e57735cb47db8`
  - 手順2（拡張ワークロード）: `596f710370cc15d37fe29f010ad7e97a6c6e732e`（差分: `diff_step2_workload.patch`）
  - 手順3（`#if CCBENCH_TRACE` 記録出力）: `201cfbd63c4066ad6e978d5a92eadc89fb62d85b`（差分: `diff_step3_trace.patch`）
  - 手順4（先行ロック A と待機 B 連携）: `54c42319a2692848425a5b9949a36d6dfece769b`（差分: `diff_step4_early_lock.patch`）
  - 手順5（別ブランチ `broken-no-read-validation`）: `cff0236ac8250787daaca0771fed21cf0d8b6053`（差分: `diff_step5_broken_branch.patch`）
- **手順2 監査結果**: `step2_workload_audit.log`
  - `[AUDIT PASS] Verified all 36 conditions x 50000 transactions = 1800000 generated transactions with zero violations.`
- **手順3 検査器単体テスト結果**: `step3_checker_selftest.log`
  - 正常直列化可能スケジュール、アボート読取（`DIRTY_READ_FROM_ABORTED_TX`）、破損値読取（`TORN_READ_VALUE_MISMATCH`）、更新消失（`SUM_MISMATCH`）、ライトスキュー循環（`SERIALIZABILITY_CYCLE`）、リードスキュー循環（`SERIALIZABILITY_CYCLE`）の全6ケースで期待どおりの判定を確認。
- **手順4 4通り（`none`, `A`, `B`, `AB`）検査結果および測定バイナリ分離証明**: `step4_4variants_audit.log`
  - `CCBENCH_TRACE=0, BACK_OFF=0` バイナリで `matched_forbidden_symbols=NONE` を確認。
  - 高衝突条件（`tuple_num=200, max_ope=32, hot_num=8, ronly=50%, 16スレッド`）で4通りすべて `[CHECK PASS]`（違反なし）。
- **手順5 故意に壊した版の検出証拠**: `step5_broken_detection.log`
  - 別ブランチ `cff0236`（Phase 2 の読み取り集合検証を除去）を実行し、検査器 `checker/check_trace` が終了コード `1` とともに
    `[VIOLATION:SUM_MISMATCH] Total DB value increase (2287159) != total committed writes (2597102)`
    を出力して違反を検出することを確認（測定用ブランチ `astrolabe-main` には一切含まれない）。

---

## 2. 全ログで `FLAGS_ycsb_rmw` が `0` であることと、ホット行以外の書き込みが「読んでから書く」になっているかの確認

- **結論**: **問題ない（ホット行以外の書き込みも 100%「読んでから書く（`READ_MODIFY_WRITE`）」になっている）**。
- **コード上の根拠**（`ccbench/include/ycsb.hh`）:
  - `FLAGS_ycsb_rmw`（既定値 `false`＝ログ表示 `0`）を参照しているのは、従来の標準 YCSB 用関数 `makeProcedure()`（`FLAGS_ycsb_hot_workload == false` のときのみ呼ばれる）だけである。
  - 本実験（`FLAGS_ycsb_hot_workload == true`）では `runHot()` → `makeHotProcedure()` が呼ばれ、コールド行の操作生成（217〜222行目）は `FLAGS_ycsb_rmw` を一切参照せず、`Ope::READ`（50%）または `Ope::READ_MODIFY_WRITE`（50%）のみを直接生成する（`Ope::WRITE` は生成されない）。また `runHot()` 実行部（483〜522行目）にも `Ope::WRITE` 分岐は存在せず（万一渡れば `ERR` で即時異常終了）、すべての書き込み操作が必ず `tx.read()` → `+1` 加算（`ycsbIncrementValue`）→ `tx.update()` の「読んでから書く」を実行する。
- **実測トレースによる証拠**（`step10_none_head32_hot1_r0_and_cold_rmw_check.log` セクション `[3]`）:
  - `FLAGS_ycsb_rmw: 0` のまま実行した実トレース（コミット `108,644` 件）を全件走査した結果：
    - コールド行操作（`key >= 1`）：`READ = 1,684,458` 件（`50.01%`）、`RMW = 1,683,506` 件（`49.99%`）、ブラインドライト `0` 件。
    - コールド行のコミット済み書き込み `1,683,506` 件のうち `write_val == read_val + 1` を満たす件数：**`1,683,506 / 1,683,506`（100.00%）**。
    - 実行終了後の全コールド行（999,999行）の最終値合計：**`1,683,506`**（コミット済みコールド RMW 数と完全一致）。

---

## 3. 「先頭・操作数32・ホット行1・読むだけ0%」の「なし」における検査器確認

- **結論**: **違反は見つからなかった**（証拠ファイル：`step10_none_head32_hot1_r0_and_cold_rmw_check.log` セクション `[1]`・`[2]`）。
  1. `Debug+ASan`（16スレッド、10,000行、1秒）：コミット `1,968` 件、中断 `26,804` 件（中断率 `0.9316`）→ `[CHECK PASS] No violations found. committed_txs=1968 aborted_attempts=26804 committed_writes=32287 total_db_increase=32287 dsg_edges=(WW:22782,WR:43850,RW:20983)`
  2. `Release`（48スレッド、1,000,000行、2秒）：コミット `108,644` 件、中断 `3,186,801` 件（中断率 `0.9670`）→ `[CHECK PASS] No violations found. committed_txs=108644 aborted_attempts=3186801 committed_writes=1792150 total_db_increase=1792150 dsg_edges=(WW:978179,WR:1848413,RW:869235)`
