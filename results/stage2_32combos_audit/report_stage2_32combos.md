# 段階2 汎用 5 改造（全 32 通り）最終 HEAD 正しさ検査・測定前監査記録

最終更新: 2026-12-24  
全 128 トレース検査 `ccbench` HEAD: `astrolabe-main` @ `2a0ed9646fd0f448879f187b9a007ddfeebe4b61`（その後 `0017` cpuset 対応および `0018` ローダ並列上限・未初期化変数初期化のみを加えた測定用最終 HEAD `76432b8f98d930ee09f768a3205e7715bbb6ae5d` に対しては、非ゼロ開始 cpuset `taskset -c 24-35` 下で `ABCDE` 4 機構すべて再検査を実施：[abcde_head_76432b8_check.tsv](./abcde_head_76432b8_check.tsv)；パッチ一式: [patches/ccbench_stage2/](../../patches/ccbench_stage2/)）  
検査器: [checker/check_trace_multitable.cc](../../checker/check_trace_multitable.cc)（単体負例テスト 8 種: [checker/self_test_multitable.py](../../checker/self_test_multitable.py)）  
再現スクリプト: [audit/run_stage2_final_head_audit.py](../../audit/run_stage2_final_head_audit.py), [scripts/stage2_workload_cli.py](../../scripts/stage2_workload_cli.py)  
Checkpoint 1 外部監査記録: [astra63_checkpoint1_audit.md](../stage2_checkpoint1_audit/astra63_checkpoint1_audit.md), [fable52_checkpoint1_audit.md](../stage2_checkpoint1_audit/fable52_checkpoint1_audit.md)

---

## 1. 監査対象（スキーマ非依存の汎用 5 改造・全 32 通り = $\{0,1\}^5$）

- **A** (`SILO_EARLY_LOCK_HOT`): `ReadIntent::ForUpdate` ＋ 行ごとの動的競合温度（`epotemp_`、単調エポック減衰・飽和時 CAS 省略）による先行ロック（`key < ycsb_hot_num` 撤廃、全 32 通り共通 `Tuple` レイアウト、$O(1)$ `early_locked_` 所有判定）
- **B** (`NO_WAIT_LOCKING_IN_VALIDATION=0`): 先行ロックおよびコミット時ロックの書込待機（2 層カノニカル順序デッドロック防止規則付き：順方向上限 $5{,}000\,\mu\text{s}$、逆方向上限 $50\,\mu\text{s}$）
- **C** (`SILO_LOCAL_BACKOFF`): 全ロック解放後のスレッド局所 SplitMix64 ジッタ付き打ち切り指数バックオフ（$t_0=2\,\mu\text{s},\, t_{\max}=256\,\mu\text{s}$、共有 `CCBENCH_BACK_OFF=0` 固定、業務意図ロールバック除外）
- **D** (`SILO_EARLY_VALIDATION`): `TxExecutor` 内部の 2 の冪 `read_set_` マイルストーン早期検証（通常操作境界および `TxExecutor::scan()` 行ループ内の双方で発火、`read_set_` 版と `node_map_` 走査節点版数を検査）
- **E** (`SILO_READER_NO_WAIT`): `read_internal()`（通常読取および `scan()`）での他者ロック遭遇時の即時中断（OFF 側は 2 層カノニカル順序待機規則）
- **共通データ競合排除 (`S2-4c`)**: `read_internal()` の楽観読取および `writePhase()` の `UPDATE` 書込を同一アドレス境界の緩和アトミック（`__ATOMIC_RELAXED`）コピー＋`__atomic_thread_fence(__ATOMIC_ACQUIRE)` に統一

---

## 2. 検査器単体負例テストおよび壊した Silo 実装（`trace_v2`）の検出検証

1. **検査器単体テスト（[self_test_multitable.py](../../checker/self_test_multitable.py)）**:
   - 正常系 1 件（多表＋範囲走査＋`TPC-C` 不変条件）で `exit=0`、および人工負例 7 件（`PHANTOM_RW` 循環、`LOST_UPDATE_READ_MISMATCH`、`TPCC_ORDERLINE_COUNT_MISMATCH`、`READ_DELETED_VERSION`、`READ_VALUE_MISMATCH`、`PHANTOM_WR`［`Insert -> Scan-miss -> Delete` 到達可能性検査］、`DSG_CYCLE`）すべてで `exit=1` 検出を確認（`8/8 PASS`）。
2. **壊した Silo 実装の実 `trace_v2` 負例検証（[negative_control_trace_v2.log](./negative_control_trace_v2.log)）**:
   - 隔離ブランチ `broken-stage2-no-read-validation` @ `7eba9f15a1e76a440abc17e600ee7fc428cb4e72`（`TxExecutor::validationPhase()` の Phase 2 読取 TID 検証・他者ロック検証・`node_map_` 検証を意図的に省略、測定用 `astrolabe-main` @ `2a0ed96` とは物理分離）をビルドして実トレースを検査器に通した結果：
     - `YCSB multi_hot[random]` (`trace_v2`): `[VIOLATION:LOST_UPDATE_READ_MISMATCH]` を検出し **`exit=1`**
     - `TPC-C wh=1` (`trace_v2`): `[VIOLATION:LOST_UPDATE_READ_MISMATCH]` を検出し **`exit=1`**

---

## 3. 最終 HEAD (`2a0ed96`) における全 32 通り × 4 機構（計 128 トレース）＋全 76 条件スモーク検査結果

証跡ファイル: [final_head_128traces.tsv](./final_head_128traces.tsv), [final_head_audit_run.log](./final_head_audit_run.log)

| 検査区分 | 条件 | 実行数 | 監査結果 |
| --- | --- | --- | --- |
| `W1_multi_hot_random_oversub` | 全 32 通り × `YCSB multi_hot[random, cnt=4]`・過飽和 `threads=8, cpu_cap=4`・1 秒（`+1` 保存則・値一致有効） | 32 トレース | **32/32 で違反は見つからなかった**（逆方向ロック待機上限中断 `12〜16,139` 回／秒が正常作動しデッドロック停止 0） |
| `W2_long_read_scan` | 全 32 通り × `YCSB long_read_mixed[use_scan=true, long_ops=64]`・8 スレッド・1 秒（範囲走査ファントム＋`+1` 保存則） | 32 トレース | **32/32 で違反は見つからなかった**（`D=1` の全 16 通りで `scan()` 内早期検証が `422,220〜1,615,444` 回発火、`D=0` は `0` 回） |
| `W3_tpcc_wh1` | 全 32 通り × `TPC-C` 1 倉庫（高競合・挿入／削除／二次索引走査）・8 スレッド・1 秒 | 32 トレース | **32/32 で違反は見つからなかった**（DSG／ファントム循環 0・全 `TPC-C` 不変条件一致） |
| `W4_bomb_htap` | 全 32 通り × `BoMB` 4 工場（`L1+S1+S2+S4` HTAP 混合）・8 スレッド・1 秒 | 32 トレース | **32/32 で違反は見つからなかった**（全 32 通りで `L1` コミット `> 0`、エポック進行 `17〜22`） |
| **128 トレース合計** | 総コミット `55,520,028` 件・総 DSG 依存辺 `684,292,247` 本 | **128 トレース** | **128/128 で違反は見つからなかった** |
| 性能バイナリ非混入検査 | Release `CCBENCH_TRACE=0, BACK_OFF=0, VAL_SIZE=8` ビルド（`none`, `ABCDE`）の `nm -C` 検査 | 6 バイナリ | **`SiloTrace` / `traceCommittedWrite` / `Backoff::backoff` シンボル混入 0** |
| CSV 全 76 条件 CLI スモーク | 学習 48 種＋検証 16 種＋実ベンチ 12 種（計 76 行、`none` 1 秒、ホールドアウト TPS 非表示） | 76 条件 | **76/76 で正常終了**（`#ShowOptParameters()` 一致、`commits > 0`、`BoMB` 全 4 条件で `L1_commits > 0`、エポック進行確認、特徴量 20 個すべて有限値） |
| `ASan + UBSan` (`ABCDE`) | `YCSB` / `TPC-C` / `BoMB` 各 1 秒（サードパーティ `masstree_cygnus` 既知 2 箇所のみ抑制） | 3 ベンチマーク | **3/3 で違反は見つからなかった**（メモリ破損・未定義動作 0） |
