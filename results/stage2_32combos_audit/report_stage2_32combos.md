# 段階2 汎用 5 改造（全 32 通り）正しさ検査・監査記録

監査日: 2026-12-23  
検査器: [checker/check_trace_multitable.cc](../../checker/check_trace_multitable.cc)（`trace_v2` 多表 WW/WR/RW + 範囲走査ファントム依存グラフ循環検査 + YCSB `+1` 保存則 + TPC-C 不変条件検査）

## 1. 監査対象
- 汎用 5 改造の組み合わせ全 32 通り（`{0,1}^5`: `none`, `A`, `B`, `C`, `D`, `E`, ..., `ABCDE`）
  - **A** (`SILO_EARLY_LOCK_HOT`): `ReadIntent::ForUpdate` ＋ 行ごとの動的競合温度（`epotemp_`）による先行ロック（`key < ycsb_hot_num` 撤廃、全 32 通り共通 `Tuple` 配置、$O(1)$ `early_locked_` フラグ、温度飽和時の不要 CAS 回避）
  - **B** (`NO_WAIT_LOCKING_IN_VALIDATION=0`): 先行ロックおよびコミット時ロックの書込待機（2 層カノニカル順序デッドロック防止規則付き：順方向上限 $5{,}000\,\mu\text{s}$、逆方向上限 $50\,\mu\text{s}$）
  - **C** (`SILO_LOCAL_BACKOFF`): 全ロック解放後のスレッド局所 SplitMix64 ジッタ付き打ち切り指数バックオフ（$t_0=2\,\mu\text{s},\, t_{\max}=256\,\mu\text{s}$、TPC-C 業務意図ロールバック除外）
  - **D** (`SILO_EARLY_VALIDATION`): `TxExecutor` 内部の 2 の冪 `read_set_` マイルストーン早期検証（`read_set_` 版および `node_map_` 走査節点版数の双方を検査、`ycsb.hh` 側の専用分岐撤廃）
  - **E** (`SILO_READER_NO_WAIT`): `read_internal()`（通常読取および `scan`）でのロック遭遇時の即時中断（OFF 側は 2 層カノニカル順序デッドロック防止待機規則）

## 2. 検査結果要約

| 検査区分 | 条件 | 実行数 | 結果 |
| --- | --- | --- | --- |
| 全 32 通り × `YCSB` | 8 スレッド・`max_ope=16, hot_num=2, ronly=30%`・1 秒 | 32 トレース | **32/32 で違反は見つからなかった**（DSG 循環 0・`+1` 保存則一致） |
| 全 32 通り × `TPC-C` | 8 スレッド・1 倉庫（高競合）・1 秒 | 32 トレース | **32/32 で違反は見つからなかった**（DSG/ファントム循環 0・全 TPC-C 不変条件一致・デッドロック停止 0） |
| 全 32 通り × `BoMB` | 8 スレッド・2 工場（L1+S1+S2+S3+S4 混合）・1 秒 | 32 トレース | **32/32 で違反は見つからなかった**（DSG/ファントム循環 0・デッドロック停止 0） |
| `ASan + UBSan` (`ABCDE`) | 4 スレッド・`YCSB` / `TPC-C` / `BoMB` 各 1 秒（`CCBENCH_TRACE=0`） | 3 ベンチマーク | **3/3 で違反は見つからなかった**（`36,838` / `7,078` / `321,251` TPS、メモリ破損・未定義動作 0、サードパーティ `masstree_cygnus` の既知 `kpermuter`/`string_slice` のみ除外） |
| 性能バイナリ非混入 | `CCBENCH_TRACE=0` ビルドの `nm -C` シンボル検査 | 3 バイナリ | **`TRACE_SYMBOLS_IN_PERF_BINARIES = 0`** |
