# Astrolabe 段階2（RQ3 本検証）事前登録実験計画書

事前登録日: 2026-12-23（段階2の本測定・モデル学習開始前に固定）  
測定前改訂（Checkpoint 1 外部監査反映）: 2026-12-23（Sirius 本測定開始前、全実測データ未取得の状態で固定）  
準拠文書: [docs/astrolabe.md](./astrolabe.md), [AGENTS.md](../AGENTS.md)  
外部設計監査（初期計画時）: [astra63_stage2_audit.md](../results/stage2_design_audit/astra63_stage2_audit.md), [fable52_stage2_audit.md](../results/stage2_design_audit/fable52_stage2_audit.md)  
外部実装・簡素化監査（Checkpoint 1）: [astra63_checkpoint1_audit.md](../results/stage2_checkpoint1_audit/astra63_checkpoint1_audit.md), [fable52_checkpoint1_audit.md](../results/stage2_checkpoint1_audit/fable52_checkpoint1_audit.md)

---

## 1. 段階2の目的と検証する問い（RQ3）

段階1（手順1〜16、[docs/stage1_report.md](./stage1_report.md)）では、拡張 YCSB 単一ホット行ワークロード（24 スレッド固定、4 改造・16 通り）において、設計変更効果の符号反転機構（RQ2）を実証し、同族ワークロード内の未知設定・未知組み合わせで予測が成立すること（結果 B）を確認した。

段階2では、段階1の限界であった「YCSB 専用フラグへの依存」「単一競合型」「固定スレッド数（CPU 非飽和）」をすべて撤廃し、**スキーマ非依存の汎用 5 設計変更（32 通り）** と **`none` 実行時競合プロファイルのみからなる汎用特徴量** を用いて、次の **「未知」の 3 段階 × 一般化の 3 軸** を検証する。

1. **未知の段階 I（同族パラメータ外挿）**: 合成 4 競合型の未知設定 16 種（[stage2_synth_val_16.csv](../workloads/stage2_synth_val_16.csv)）
2. **未知の段階 II（競合の型のまるごと除外: Leave-One-Contention-Type-Out, LOCTO）**: 合成 4 競合型（`single_hot`, `multi_hot`, `zipf_skew`, `long_read_mixed`）のうち 1 型を学習・モデル選択から完全に除いた 3 型学習モデルによる、除外した競合型の予測
3. **未知の段階 III（別ベンチマークへのゼロショット転移）**: 学習・ハイパーパラメータ調整に一切使用しない実アプリケーションベンチマーク **`TPC-C`**（8 条件）および **`BoMB`**（HTAP 型部品表ベンチマーク、4 条件）（[stage2_holdout_real_12.csv](../workloads/stage2_holdout_real_12.csv)）

---

## 2. スキーマ非依存の汎用 5 設計変更（32 通り = $\{0,1\}^5$）

土台は CCBench の **Silo** とし、32 通りすべてのビルドで `Tuple` 構造体のメモリレイアウト（`Tidword tidword_` + 64-bit `Epotemp epotemp_` + `TupleBody body_`）および `ReadElement` / `WriteElement` のフラグレイアウト（`early_locked_`, `intent_`）を完全同一に保つ。楽観的読取およびコミット時書込の共有ペイロード転送は、C++ メモリモデル上のデータ競合を排除するため全 32 通り共通の word-wise `relaxed` 原子ロード／ストア＋`acquire` フェンスで行う。また、段階1の共有適応型 `CCBENCH_BACK_OFF` は全 32 通りで `0`（無効）、`CCBENCH_VAL_SIZE` は `8`（64-bit ペイロード）に固定する。

| 記号 | CMake / コンパイルスイッチ | OFF (`0`: 基準 `none`) | ON (`1`: 変更あり) |
| --- | --- | --- | --- |
| **A** | `SILO_EARLY_LOCK_HOT` (`0`/`1`) | 更新意図宣言を無視し、全読取を楽観的読取＋コミット時ロックで行う | `ReadIntent::ForUpdate` 付きポイント読取のうち、行ごとの動的競合温度 $T_{\text{eff}} \ge \tau$（$\tau = 4$ 競合/epoch）の高温行を読取前に排他ロックする |
| **B** | `NO_WAIT_LOCKING_IN_VALIDATION` (`1`=OFF / `0`=ON) | 書込ロック競合（`A` の先行ロックおよびコミット時 `lockWriteSet()`）で即時中断する | 書込ロック競合時にスピン待機する（2層カノニカル順序デッドロック防止規則付き） |
| **C** | `SILO_LOCAL_BACKOFF` (`0`/`1`) | 中断後の待機なし | 競合中断時に全ロック解放後、スレッド局所ジッタ付き打ち切り指数バックオフ $t \sim U(0, \min(t_{\max}, t_0 2^k))$（$t_0 = 2\,\mu\text{s},\, t_{\max} = 256\,\mu\text{s}$、`_mm_pause()` による `rdtscp` スピン待機、コミットおよび業務意図ロールバック時 $k \leftarrow 0$）を行う |
| **D** | `SILO_EARLY_VALIDATION` (`0`/`1`) | 検証はコミット時 `validationPhase()` のみ | `TxExecutor` 内部で `read_set_` 要素数が $4, 8, 16, 32, \dots$（2 の冪マイルストーン）以上に達した後の次操作（`read_with_intent`, `update`, および `scan` ループ内の各行読取直前）で、`read_set_` の版（`epoch`/`tid`、自身の先行ロック行を除外、他者 `lock` ビット単独は無視）と範囲走査 `node_map_` の節点版数（`full_version_value()`）を早期検証する |
| **E** | `SILO_READER_NO_WAIT` (`0`/`1`) | `read_internal()`（通常読取および `scan`）で他者がロック中の既存行に遭遇した際、ロック解放までスピン待機する（2層カノニカル順序デッドロック防止規則付き） | `read_internal()` で他者がロック中の既存行に遭遇した際、待機せず即座に中断する（`status_ = aborted`） |

### 2.1 変更仕様の厳密な補足

1. **機械的な更新意図宣言（`ReadIntent::ForUpdate`）**:
   - 同一トランザクション手続き内で、読取直後に同一 `(Storage, key)` に対して無条件に `tx.update()` を発行する Read-Modify-Write ポイント読取のみに機械的に `ReadIntent::ForUpdate` を付与する：
     - 拡張 YCSB: `READ_MODIFY_WRITE` 操作
     - `TPC-C`: `NewOrder::{District, Stock}`, `Payment::{Warehouse, District, Customer}`, `Delivery::{Order, Customer}`
     - `BoMB`: 実効箇所は `UpdateMaterialCostMaster::MaterialCostMaster`（`S1`）（※未呼出ヘルパ `upsert_item_manufacturing_master` にも機械的規則として付与されているが実行時には呼ばれない）
   - それ以外のすべてのポイント読取および `scan()` は既定値 `ReadIntent::ReadOnly` とする。ホットキー判定やテーブル名分岐はワークロード側・CC 側の双方に一切置かない。
   - 先行ロック所有判定は段階1の線形探索 `holdsEarlyLock()` を廃し、`ReadElement` / `WriteElement` の `early_locked_` フラグで $O(1)$ 判定とする。
2. **近似競合温度の単調更新規則（`A=1` のみ有効）**:
   - `A=1` において `read_early_lock_tuple()`・`lockWriteSet()` でロック競合に遭遇した行、および `validationPhase()`・`earlyValidation()` で版不一致または他者ロックにより失敗した行の `epotemp_` を加算する。
   - 40 ms エポック進行時は単調エポック $e_{\text{eff}} = \max(\text{GlobalEpoch}, \text{old.epoch})$ を用いて経過エポック数 $\Delta e$ に対し `temp >> min(31, \Delta e)` で指数減衰させる（エポック逆行を禁止）。温度語自体の CAS 競合によるスピンを防ぐため最大試行回数は `kTempBumpMaxAttempts = 4`（失敗時は加算を捨てる近似カウンタ、また既に `(TEMP_MAX=20, e_eff)` に飽和している場合はキャッシュライン無効化を避けるため CAS を発行しない）、発火閾値は $\tau = 4$ に固定する。
3. **2層カノニカル順序デッドロック防止規則と診断出力（`B=1` および `E=0` 共通）**:
   - 現在 `TxExecutor` が保持している全既存行ロック（先行ロックおよび `lockWriteSet()` 取得済み接頭辞；未コミット新規 `INSERT` 行は除外）の `(Storage, key)` と要求対象 `(s, key)` を比較し、32 スピンごとに `rdtscp()` で経過時間を検査する：
     - **順方向待機**（保持ロックなし、または全保持ロック $< (s, key)$）：緊急ウォッチドッグ上限 $5{,}000\,\mu\text{s}$（5 ms）まで待機を許可する。
     - **逆方向待機**（いずれかの保持ロック $\ge (s, key)$）：循環待機の可能性があるため、最大 $50\,\mu\text{s}$ スピンしても解放されなければクリーンに中断する。
   - 全 32 ビルド・全ベンチマーク実行の終了時に、ワーカー局所カウンタの合計として以下の 4 診断値を無条件に出力して記録する：
     `silo_wait_timeout_aborts`（待機上限到達による中断回数）、`silo_early_val_checks`（`D` 早期検証実行回数）、`silo_early_val_aborts`（`D` 早期検証による中断回数）、`silo_final_global_epoch`（終了時グローバルエポック）。

---

## 3. 測定前に固定する機構仮説（事前登録予想）

1. **`A`（動的先行ロック）と `B`（書込待機）**:
   - 単一・少数ホット行かつ更新比率が高く順方向アクセス（`single_hot`, `multi_hot[canonical]`）では、`A+B` が無駄な投機実行と再試行を排他待ち行列に変換して大幅な正の効果（超加法的シナジー）を生む。
   - 一方、競合行の読取専用比率が高い条件（`conflict_readonly_share` 大）や長時間の読取・走査トランザクションが混在する条件（`long_read_mixed`, `BoMB`）では、`A` が長時間排他ロックを保持して読取側を阻害し負に反転する。
   - **実行環境 `(threads, cpu_cap)` との相互作用**: 非過飽和環境（`threads == cpu_cap`）ではスピン待機 `B=1`（特に `AB`）が得になりやすいが、**過飽和環境（`threads=96, cpu_cap=48`、2 NUMA ドメインへの 96 スレッド多重配置）** ではロック保持者のプリエンプションおよびスピン待機とのコア競合により `B` の利得が縮小または負に反転しやすい（※ `(96, 96)` と `(96, 48)` の間では CPU 過飽和度と使用 NUMA ノード数 `4 vs 2` が同時に変化するため、解釈は「過飽和 2-NUMA 環境条件との関連」として記述し、単一因子の厳密な因果分離は主張しない）。
2. **`C`（スレッド局所ジッタ付きバックオフ）**:
   - `C` は `_mm_pause()` によるビジーウェイトであり OS スケジューラへ CPU を譲渡（`sched_yield`）するものではないが、**全ロック解放後の再試行間隔をランダムに分散し、ホット行 `tidword_` キャッシュラインへの同時 CAS・コヒーレンス嵐を抑制する**機構として働く。
   - `B=0` の高競合更新下や逆方向複数ロック競合（`multi_hot[random]`, 高競合 `zipf_skew`）では連続衝突を分散して正に働く一方、`AB` の順方向待機行列が成立している環境では不要な休止遅延により負の相互作用（`A×C` / `A×B×C`）を示す。
3. **`D`（冪乗マイルストーン早期検証）**:
   - 読取のみ 4 件以下で即コミットする短トランザクションでは発火せず効果 $\approx 0$ となる（なお 4 件目が RMW の場合は 4 件目の `update()` 直前に 1 回発火する）。読取数が多いが競合が末尾のみの条件では検証オーバーヘッドおよび Masstree 節点ロックの一時変化検知により微小な負となり得る一方、**前半でホット行・走査節点を読んだ後に長いポイント読取または長距離 `scan()` を続ける条件**（`single_hot[head, ops=32]`, `long_read_mixed`［`use_scan=1` の走査途中発火を含む］, `TPC-C` `NewOrder`/`StockLevel`, `BoMB` `L1`）では無駄な後半読取を打ち切って正に寄与する。
4. **`E`（読取ロック競合時の即時中断）**:
   - `A=0` ではコミット時のロック保持が極めて短いため、`E=1` は「直後に解放されるロックで即中断する」分だけゼロ〜微小な負となる。
   - `A=1` かつ逆方向複数ロック（`multi_hot[random]`）や読取・更新混在下で、**読取側自身が先行ロックを保持したまま他者の先行ロック行を読む条件**では、`E=0` の $50\,\mu\text{s}$ 待機が自身の保持ロックを長引かせるのに対し、`E=1` が即座に中断・解放して連鎖待機を削り正の相互作用（`A×E`）を生む。

---

## 4. 24 学習設計 / 8 未知設計の分割、目的変数集約規則、2 期分離スケジュール

### 4.1 24 学習設計 / 8 未知設計

- **学習用 24 通り**:
  `none`, `A`, `B`, `C`, `D`, `E`, `AB`, `AC`, `AE`, `BC`, `BD`, `CD`, `CE`, `DE`, `ABC`, `ABD`, `ABE`, `ACE`, `BCD`, `BCE`, `CDE`, `ACDE`, `BCDE`, `ABCDE`
  - 主モデル（主効果 5 ＋ 2 次相互作用 10 ＝ 15 項、`none` 切片固定後）の計画行列ランク `15/15`（切片込み `16/16`）、残差自由度 `23 - 15 = 8`。
  - 感度分析用 18 項モデル（＋`ABC, ABE, ACE`）のランク `18/18`（切片込み `19/19`）、残差自由度 `23 - 18 = 5`。
  - 学習内の直接単一変更 $\Delta$ 比較対 `46` 本（各変更 9〜10 本）。
- **未知（ホールドアウト）8 通り**:
  `AD`, `BE`, `ACD`, `ADE`, `BDE`, `ABCD`, `ABCE`, `ABDE`
  - 学習↔未知の境界 $\Delta$ 比較対 `28` 本、未知設計同士の純粋 $\Delta$ 比較対 `6` 本（全変更 A〜E を網羅）。

### 4.2 3 反復の目的変数集約規則（外れ値除去なし）

- 外れ値の削除や都合の良い反復の選別は一切行わない。
- 各ワークロード $W$・設計 $c$ について、計装オフ（`-record_baseline_features=false`）の $R = 3$ 反復（各 `extime = 5s`、反復ごとに測定対象設計集合の実行順を独立乱数シャッフル）から得たコミット数 $\mathrm{commits}_r(W, c)$ に対し、`result.cc` の整数切り捨てを避けた実効コミットレート $\mathrm{TPS}_r(W, c) = \mathrm{commits}_r(W, c) / 5.0$ を用い、**対数スループットの算術平均**
  $$\bar{\ell}(W, c) = \frac{1}{R} \sum_{r=1}^{R} \ln\!\big(\max(1.0,\ \mathrm{TPS}_r(W, c))\big)$$
  をセル代表値とする。
- 対 `none` 対数速度比の目的変数は、**同一フェーズ・同一物理計算ノード上で測定した計装オフ `none`** を分母として
  $$y(W, c) = \bar{\ell}(W, c) - \bar{\ell}(W, \text{none}_{\text{target}})$$
  と定義する（定義より $y(W, \text{none}) \equiv 0$）。特徴量計測専用 `none`（`-record_baseline_features=true`、3 反復の算術平均特徴ベクトル $\mathbf{z}(W)$）は目的変数 $y$ の分母には一切使用しない。
- いずれかの実行が非ゼロ終了コード、`#ShowOptParameters()` 不一致、エポック未進行（`silo_final_global_epoch < 2`；`GlobalEpoch` 初期値は `1`）、基準 `none` での `commits == 0`、または完全無応答（`commits == 0` かつ `aborts == 0`）となった場合は、失敗実行の raw ログを保存した上で即座にジョブ異常として停止し、**途中停止したジョブの部分データは一切学習・評価に混ぜずジョブ単位で取り直す**。なお候補 CC（$c \ne \text{none}$、例：書込待機なし先行ロック `A` の逆方向複数ホット行過飽和条件）で正常稼働（`rc == 0`、`aborts > 0`、`silo_final_global_epoch >= 2`）のまま激しいライブロックにより 5 秒間の `commits` が `0`〜数件となった場合は、外れ値除去なし規則に従い実測の準ライブロック結果としてそのまま $\max(1.0, \mathrm{TPS}_r)$ で記録する（準ライブロックセルは大きな負の $y$ を持つため RMSE への寄与が大きいことも事前に織り込む）。また `BoMB` では短トランザクションのみによる見かけの高 TPS やエポック進行阻害を防ぐため、種別別コミット数（`L1: UpdateProductCostMaster`, `S1..S5`）および `silo_final_global_epoch` を全実行で記録し、`none` 基準実行で `L1` コミット数が正（$> 0$）かつエポックが正常進行（$\ge 2$）することを確認する（候補 CC $c \ne \text{none}$ で競合により `L1` コミットが `0` となった場合も主指標の総 `TPS` からは事後除外せず、設計別の `L1` コミット数・ゼロ発生率を副次診断として併記する；[stage2_holdout_real_12.csv](../workloads/stage2_holdout_real_12.csv) の `S2_R09..S2_R12` は `l1 + s1 + s2 + s3 + s4 == threads`［`bomb_s5_th = 0`］および実効テーブル規模・`base_product_size_per_factory=1` を測定前に明示設定済み。また CSV の `seed=20261224` はワークロード一覧サンプリング用の固定乱数種であり、実行時のワーカー乱数は `Xoroshiro128Plus` 標準の実行時初期化に従う）。

### 4.3 リークとジョブ間ドリフトを同時に防ぐ 2 期測定スケジュール

1. **第 1 期測定（凍結前・Sirius Phase A）**:
   - [stage2_synth_train_48.csv](../workloads/stage2_synth_train_48.csv)（4 競合型 × 12 種 = 48 種）について、**特徴量計測専用 `none`**（`-record_baseline_features=true`、3 反復）と、**計装オフの目的変数用 24 学習設計**（各 3 反復、各 5 秒）のみを測定する。
   - この時点では、未知 8 設計・未知合成 16 種・`TPC-C`・`BoMB` の性能測定データは存在しない。
2. **予測器の学習・入れ子交差検証・凍結コミット**:
   - 第 1 期データのみを用いて、後述 §5.2 の厳密な分離規則に従い以下 **計 5 個の凍結モデル**（SHA256 ハッシュ付き JSON）と比較ベースライン `(b), (c), (d)` および評価コードを Git コミット＆プッシュして固定する（以後一切変更しない）：
     - `frozen_stage2_full48.json`: 合成学習 48 種 × 24 設計で学習した最終モデル（未知設計 8 通り・未知合成 16 種・`TPC-C` 8 条件・`BoMB` 4 条件の評価に使用）
     - `frozen_stage2_locto_<excluded_family>.json`（4 個）: 4 競合型のうち 1 型（12 種）を特徴標準化・モデル選択・ハイパーパラメータ選択・学習のすべてから完全に除外し、残り 3 型（36 種 × 24 設計）のみで構築したモデル
3. **第 2 期測定（凍結後・Sirius Phase B）**:
   - **学習 48 種の未知 8 設計（同一ノード `none` 再測定付き）**: ジョブ間・物理ノード間のドリフト混入を防ぐため、各ワークロードを単一物理ノード上で **計装オフ `none`（分母用）＋ドリフト監査用既知設計 `AB` ＋未知 8 設計の計 10 設計 × 3 反復** で測定する。未知 8 設計の $y_{\text{B}}(W, c)$ は同一ノード上の Phase B `none` を分母とし、併せて $|\bar{y}_{\text{B}}(W, \text{AB}) - \bar{y}_{\text{A}}(W, \text{AB})|$ により期をまたぐ再現性を検証・報告する。
   - **未知合成 16 種**（[stage2_synth_val_16.csv](../workloads/stage2_synth_val_16.csv)）の特徴量用 `none`（3 反復）＋計装オフ **全 32 設計**（各 3 反復、同一ワークロードは同一物理ノード上で完結）
   - **実ベンチマーク 12 条件**（[stage2_holdout_real_12.csv](../workloads/stage2_holdout_real_12.csv)：`TPC-C` 8 条件 ＋ `BoMB` 4 条件［`bomb_s5_th = 0` を明示］）の特徴量用 `none`（3 反復）＋計装オフ **全 32 設計**（各 3 反復、同一ワークロードは同一物理ノード上で完結）

---

## 5. ベンチマーク非依存の縮小特徴量・候補モデル・評価基準

### 5.1 予測入力特徴量 $\mathbf{z}(W)$（主解析 13 次元、ベンチマーク固有設定値ゼロ）

`-record_baseline_features=true` 指定の `none` 専用実行では raw ログに全 20 個の `BASELINE_FEAT` 指標を出力・保存するが（※ `record_features_` は全 32 ビルド共通の実行時 `const bool` 分岐であり、`false` 時は時計読取・カウンタ更新・256 スロット `(Storage, key)` ハッシュ Space-Saving スケッチをすべてバイパスする）、48 学習ワークロード（LOCTO 各折では 36 ワークロード）に対する過剰パラメータ化と多重共線性を防ぐため（Checkpoint 1 監査指摘）、**モデル入力に用いる特徴量を測定前に以下の非冗長な 13 個へ固定**する：

- **環境特徴量（2 個）**:
  1. `log2_threads` = $\log_2(\text{threads})$
  2. `oversub_log2` = $\log_2(\text{threads} / \text{cpu\_cap})$
- **`none` 実行時競合プロファイル特徴量（11 個）**:
  3. `abort_rate`（競合中断率）
  4. `reader_lock_wait_rate`（`read_internal()` でのロック遭遇率）
  5. `avg_read_set`（$\ln(1 + \overline{|R|}_{\text{commit}})$）
  6. `avg_write_set`（$\ln(1 + \overline{|W|}_{\text{commit}})$）
  7. `for_update_share`（全読取中の `ReadIntent::ForUpdate` 割合）
  8. `scan_op_share`（全読取中の `scan()` 経由タプル割合）
  9. `abort_share_lock_fail`（競合中断中のロック取得失敗割合）
  10. `first_conflict_rel_pos`（検証失敗試行における最古失敗読取の相対位置 $(i_{\text{first}} + 0.5)/|R|$、失敗 0 件時は中立値 $0.5$）
  11. `conflict_readonly_share`（検証失敗試行の最古失敗タプル中の `ReadIntent::ReadOnly` 割合）
  12. `conflict_top1_share`（256 スロット `(Storage, key)` 64-bit ハッシュ Space-Saving スケッチによる最頻競合キー占有率）
  13. `conflict_top8_share`（同スケッチによる上位 8 競合キー占有率）

> **除外した 7 指標（記録のみ・予測器不使用）**: `log2_numa_nodes`（4 環境点に対し飽和）、`write_to_read_ratio`（`avg_read_set`, `avg_write_set` の決定的関数）、`abort_share_tid_changed`・`abort_share_val_locked`（中断理由比率の定数和冗長）、`log_tps_per_thread`・`avg_abort_ops_work`（集合サイズとの強共線性）、`retry_speedup_ratio`（裾の重い時間比ノイズおよび `BoMB` 対象選択再試行の影響）。

- **標準化とゼロ分散・外挿ガード**:
  各学習分割 $\mathcal{T}$ の平均 $\mu_j$・標準偏差 $\sigma_j$ のみを用いて $\tilde{z}_j(W) = (z_j(W) - \mu_j)/\sigma_j$ と標準化する。$\sigma_j < 10^{-8}$（例：`long_read_mixed` 除外 LOCTO 折での `scan_op_share`）の列は $\tilde{z}_j(W) \equiv 0$ とし、未知ワークロード予測時は極端な線形外挿爆発を防ぐため $\tilde{z}_j(W) \in [-4.0, +4.0]$ にクリップする。

### 5.2 設計基底 $\phi(c)$、`(d)` 縮小分解モデル（2 種）、およびリークゼロ選択規則

- **主設計基底 $\phi(c) \in \{0,1\}^{15}$**:
  設計ベクトル $c = (A, B, C, D, E) \in \{0,1\}^5$ に対し、**主効果 5 項（`A, B, C, D, E`）＋ 2 次相互作用 10 項（`AB, AC, AD, AE, BC, BD, BE, CD, CE, DE`）の計 15 基底** を主解析に固定する（$\phi(\text{none}) = \mathbf{0} \implies \hat{y}(W, \text{none}) \equiv 0$、学習 23 非 `none` 設計に対する残差自由度 `8`）。なお主要 3 次項 3 個（`ABC, ABE, ACE`）を加えた 18 基底（残差自由度 `5`）は、事前指定した感度分析としてのみ副次報告する。

- **特徴非依存モデル `(d)` への明示的縮小分解と候補モデル（閉形式 2 種のみ）**:
  各設計基底 $m \in \{1,\dots,15\}$ の重みを、**非正則化の特徴非依存平均 $\theta_{0,m}$**（数値安定化 $\epsilon = 10^{-6}$ のみ）と、**正則化される特徴依存偏差 $g_m(\tilde{\mathbf{z}}(W))$** の和として明示的に分解する：
  $$\hat{y}(W, c) = \sum_{m=1}^{15} \phi_m(c)\,\Big(\theta_{0,m} + g_m\big(\tilde{\mathbf{z}}(W)\big)\Big)$$
  これにより、正則化強度 $\lambda \to \infty$ の極限で $g_m(\tilde{\mathbf{z}}) \to 0$ となり、根拠の弱い基底項は数学的に厳密にベースライン `(d)`（$\boldsymbol{\theta}_0^\top \phi(c)$）へ縮小退化する。独自勾配ブースティング木は過学習防止のため候補から除外し、以下の閉形式リッジ回帰 2 種のみを比較する：
  1. **`grouped_linear_ridge`（主候補）**: $g_m(\tilde{\mathbf{z}}) = \boldsymbol{\beta}_m^\top \tilde{\mathbf{z}}$（$\sum_{i \in \mathcal{T}} \tilde{\mathbf{z}}_i = \mathbf{0}$ により $\theta_{0,m}$ と直交）。ハイパーパラメータは主効果群 $\lambda_{\text{main}}$ と 2 次相互作用群 $\lambda_{\text{pair}}$ の 2 個のみとし、固定有限格子 $\{1, 3, 10, 30, 100, 300, 1000\}^2$（49 点）から選ぶ。
  2. **`grouped_rbf_ridge`（非線形補助候補）**: 学習集合 $N = |\mathcal{T}|$ 上の RBF カーネル $k(\mathbf{u}, \mathbf{v}) = \exp(-\gamma \|\mathbf{u} - \mathbf{v}\|_2^2)$ に対し、学習集合平均を引いた中心化カーネル行列 $\tilde{K} = H K H$（$H = I_N - \frac{1}{N}\mathbf{1}\mathbf{1}^\top$；予測時は $\tilde{k}(\tilde{\mathbf{z}}, \cdot) = (k(\tilde{\mathbf{z}}, \tilde{\mathbf{z}}_1.._N) - \frac{1}{N}\mathbf{1}^\top K) H$）を用いることで $\theta_{0,m}$ と直交させ、双対リッジ正則化 $\min_{\boldsymbol{\alpha}} \sum_{(i,c)} r_{i,c}^2 + \lambda \sum_{m=1}^{15} s_{g(m)}^{-2}\, \boldsymbol{\alpha}_m^\top \tilde{K} \boldsymbol{\alpha}_m$ により $g_m(\tilde{\mathbf{z}}) = \sum_{i \in \mathcal{T}} \alpha_{i,m} \tilde{k}_i(\tilde{\mathbf{z}})$ を閉形式推定する。ハイパーパラメータは固定有限格子 $\gamma \in \{1/26, 1/13, 2/13\}$、2 次項スケール $s_{\text{pair}} \in \{0.5, 1.0\}$（$s_{\text{main}} = 1$）、$\lambda \in \{0.3, 1, 3, 10, 30, 100\}$（計 36 点）から選ぶ。
  - **内側交差検証とタイブレーク規則**: 各内側交差検証折の内部でも特徴標準化 $(\mu_j, \sigma_j)$ および中心化カーネル統計を内側学習折のみから再計算する。選択スコアが $10^{-12}$ 以内で同値となった場合は、より単純・高正則化側（`grouped_linear_ridge` 優先、次いで $\lambda_{\text{pair}}$ 大 → $\lambda_{\text{main}}$ 大／$\lambda$ 大 → $\gamma$ 小）を一意に選ぶ。

- **LOCTO 評価リークを完全に遮断する入れ子（Nested）モデル選択規則**:
  1. **`frozen_stage2_full48.json`**: 第 1 期 48 種の 4 分割 LOCTO 交差検証 $\Delta$-RMSE（重み `0.7`）と 48 分割 LOWO 交差検証 $\Delta$-RMSE（重み `0.3`）の加重平均を最小化するモデル種別・格子点を選び、48 種すべてで再学習して凍結する。
  2. **`frozen_stage2_locto_<excluded_family>.json`（各折独立）**: 競合型 $F$（12 種）を除外したモデルでは、**除外型 $F$ のデータをモデル種別選択・格子選択・標準化・比較ベースライン `(b), (c), (d)` 構築のいかなる段階でも一切参照しない**。残り 3 競合型（36 種）の内部で行う **内側 3 分割 LOCTO 交差検証**（24 種学習 / 12 種検証 × 3 折、重み `0.7`）と **内側 36 分割 LOWO 交差検証**（重み `0.3`）の加重平均 $\Delta$-RMSE のみでモデル種別・格子点を選び、当該 36 種で学習して凍結する。

### 5.3 比較ベースラインと評価指標・統計検定・成功判定基準

- **比較相手**（`full48` 用は 48 種、各 LOCTO 折用は当該 36 種のみから構築して凍結）:
  - `(a)` 常に `none`（$\hat{y} \equiv 0$）
  - `(b)` 学習データで平均対数速度比 $\overline{y}(c)$ が最大の単一組み合わせを常に選択
  - `(c)` **同一の 13 次元 `none` 特徴量 $\mathbf{z}(W)$ から学習データのみで自動構築して凍結した浅い決定木規則**（深さ $\le 2$、最小葉ワークロード数 $\ge 4$、各葉で学習平均最良設計を選択するスキーマ非依存の規則ベースライン）
  - `(d)` **競合特性を使わない設計のみモデル**（$\hat{y}(W, c) = \boldsymbol{\theta}_0^\top \phi(c)$、15 主基底の最小二乗推定）

- **報告指標と辺集合・選択候補集合の厳密定義**:
  - **Phase A / Phase B の $\Delta$ 辺区分（2026-12-24 モデル学習前・§4.3 整合化追記）**:
    - 学習 48 種の未知設計評価（軸 2）では、**Phase B 内で完結する未知 8 設計同士の純粋 $\Delta$ 辺 `6` 本（および未知 8 設計の対 Phase B `none` $y$-RMSE）を期またぎドリフトのない主指標**とし、Phase A の $y_{\text{A}}$ と Phase B の $y_{\text{B}}$ の差を用いる境界 $\Delta$ 辺 `28` 本は「期をまたぐ境界比較」として分離報告する（併せて Phase A/B 共通測定の `AB` についてドリフト診断量 $|\bar{y}_{\text{B}}(W, \text{AB}) - \bar{y}_{\text{A}}(W, \text{AB})|$ の平均・最大を報告する）。
    - `synth_val_16` および実ベンチマーク 12 条件（`TPC-C` 8 + `BoMB` 4）は全 32 設計を同一 Phase B 物理ノード上で測定するため、全 32 設計間の単一ビット追加対 `80` 本すべてが同一期内で完結する。
    - 一方、**LOCTO（除外競合型 12 種 × 4 折）** は §4.3 のとおり既知 24 設計を Phase A（対 Phase A `none` 比 $y_{\text{A}}$）、未知 8 設計を Phase B（対 Phase B `none` 比 $y_{\text{B}}$）で測定する構成であるため、全 32 設計の評価では各期の同一ノード `none` で正規化した $(y_{\text{A}}, y_{\text{B}})$ を結合して主判定を行うとともに、**期内完結辺（Phase A 内 `46` 本・Phase B 内 `6` 本＝未知競合型×未知設計の軸 3）と期またぎ境界辺（`28` 本）および `AB` ドリフト量を必ず分離併記**する。また Phase A で確認された急落セル（$y < -4.605$、対 `none` 1% 未満）の影響を透明化するため、主判定（全セル・仕様不変）に加えて「急落セル／非急落セル別の誤差内訳」および「解釈用の最良線形リッジ係数表」を Phase A 後に追加した副次分析として明記のうえ併記する。
  - **選択性能（Regret）の候補集合 $\mathcal{C}$**: 全 32 設計の評価が可能となる未知ワークロード 3 主区分（`synth_val_16`・LOCTO・実ベンチマーク 12 条件）では、実測オラクルを全 32 設計 $\mathcal{C}_{32}$ の最大値 $\max_{c \in \mathcal{C}_{32}} y(W, c)$ とし、提案モデルと `(d)` は $\arg\max_{c \in \mathcal{C}_{32}} \hat{y}(W, c)$、`(a)` は `none`、学習設計のみを知る `(b)`・`(c)` は $\mathcal{C}_{24} \subset \mathcal{C}_{32}$ から選んだ設計を同一 $\mathcal{C}_{32}$ オラクルに対して評価する（加えて `(b)`・`(c)` との同一候補集合比較のため $\mathcal{C}_{24}$ 限定オラクルに対する Regret も補助併記する）。一方、学習 48 種の未知 8 設計のみの評価（$\mathcal{C}_8$）では、未知設計に対する予測値を持つ `(a)`（対 `none` 基準 $0$）・`(d)`・提案モデルで $\mathcal{C}_8$ 選択を比較する。
  1. **主指標 1（個別変更効果の予測誤差）**: 単一ビット追加対 $(P, P+d)$ にわたる $\Delta(P, d, W) = y(W, P+d) - y(W, P)$ の **$\Delta$-RMSE** および `(d)` に対する削減率（全体および変更 `A〜E` 別）
  2. **主指標 2（対 `none` 速度比の予測誤差）**: 非 `none` 設計にわたる $y(W, c)$ の **$y$-RMSE** および `(d)` に対する削減率
  3. **選択性能指標**: 選んだ組み合わせ $\hat{c}(W)$ の実測最良に対する **平均遅れ（Mean Regret %）** $= 100 \times (1 - \exp(y(W, \hat{c}) - \max_{c \in \mathcal{C}} y(W, c)))$、**最大遅れ（Max Regret %）**、および参考指標としての **実測最良から 2% 以内達成率**（同値時は辞書順最小の設計コードを選択；また 32 設計最大値の測定ノイズ上振れを点検するため反復分割交差評価［rep 1 でオラクル/評価を分離］も補助併記する）
  4. **補助指標**: ワークロード内 Spearman 順位相関 $\rho$（同順位平均ランク処理）、および実質効果領域（$|\Delta_{\text{actual}}| \ge 0.05$）での $\Delta$ 符号一致率
  5. **統計的不確実性の定量化**: ワークロード単位の **対ブロック・ブートストラップ法**（`10,000` 回リサンプリング、固定乱数種 `20261224`、同一ワークロード内の全設計・全 $\Delta$ 辺を一体として抽出）により、`RMSE(model) - RMSE(d)`・削減率・Mean Regret 差の **95% パーセンタイル信頼区間** を算出する（「有意に小さい」とは当該差の 95% ブートストラップ信頼区間の上限が `0` 未満であることを指す）。

- **事前登録する RQ3 主判定基準（対象を次の 3 主評価区分［いずれも全 32 設計評価］に固定）**:
  結果を見てからモデル・特徴量・基準を変更せず、(I) 未知合成検証 `synth_val_16`（16 条件 × 全 32 設計）、(II) 完全入れ子 `LOCTO`（除外型合計 48 条件 × 全 32 設計）、(III) ゼロショット実ベンチマーク `holdout_real_12`（`TPC-C` 8 条件 + `BoMB` 4 条件合算 × 全 32 設計；ベンチマーク別内訳も併記）の 3 主評価区分について判定する：
  - **予測精度基準**: $\Delta$-RMSE および $y$-RMSE が競合特性を使わないモデル `(d)` より小さく、対ブロック・ブートストラップ 95% 信頼区間の上限が `0` 未満であること（特に未知合成検証 16 種および完全入れ子 LOCTO で **15% 以上の誤差削減**、ゼロショット実ベンチマーク `TPC-C` + `BoMB` 12 条件で **`(d)` を上回る誤差削減［削減率 $> 0\%$、目標 $\ge 10\%$］**）。
  - **設計選択基準**: 平均遅れ（Mean Regret %）が固定選択 `(a)`, `(b)`, `(d)` のすべてより小さく、浅い決定木規則 `(c)` と同等以下であること。
  - いずれかの区分・ベンチマーク・変更で基準を満たさない場合は、隠さず「どの競合型・どの変更でなぜ外れたか」を診断カウンタと特徴量分布から特定して報告する。

---

## 6. 正しさの検査規律と Sirius 測定ガード

1. **多表・走査・挿入削除対応ブラックボックス検査器（`checker/check_trace_multitable`）**:
   - `(Storage, key_hex)` 単位のバージョン連鎖・削除版読取禁止検査・操作ごとの読取値／最終値一致検査（YCSB `+1` 保存則）・DSG 循環検査・全生存区間に対する固定点到達可能性に基づく `Insert -> Scan-miss -> Delete`（複数回再挿入キーを含む）ファントム検査、および `TPC-C` 整合性不変条件（$W\_YTD = \sum D\_YTD$、$D\_NEXT\_O\_ID - 1 = \max O\_ID = \max NO\_O\_ID$ 等）を検査する（注：範囲走査の完全状態の逐次再生ではなく、記録された範囲境界と全挿入・削除生存区間上の DSG 到達可能性に基づくファントム検査であり、複数生存区間キーの検査件数 `multi_interval_checks` も出力に明示する）。
   - 単体テスト 9 種（正常系 1 件＋人工負例 8 件、`self_test_multitable.py`）に加え、実際にコミット時の読み取り検証を省いた壊した Silo 実装ブランチの `trace_v2` 実行トレースを検査器に通し、確実に `VIOLATION`（終了コード `1`）で検出できることを実証・記録する。
   - **測定に使用する最終 `ccbench` `HEAD` コミット** に対し、全 32 通り（$\{0,1\}^5$）× 複数競合機構（`multi_hot[random]` 過飽和・`long_read_mixed[use_scan=true]`・`TPC-C`・`BoMB`＝計 128 トレース）を検査器に通し、違反が見つからないこと、および CSV 全 76 条件のフラグ変換スモーク実行が正常終了することを確認してから Sirius 測定へ進む。
2. **Sirius PBS ジョブ強制ガード**:
   - 各 PBS ジョブの冒頭で `lscpu`・`numactl --hardware` を記録し、実機 TSC 周波数を動的較正して全実行に `-clocks_per_us=<calibrated>` を明示指定する（既定値 `2100` の暗黙使用を禁止）。
   - 性能測定用 32 バイナリはすべて `-DCMAKE_BUILD_TYPE=Release -DCCBENCH_BACK_OFF=0 -DCCBENCH_VAL_SIZE=8 -DCCBENCH_TRACE=0`（明示並列数 `-j 16`）でビルドし、`nm` によるトレースシンボル混入ゼロ検査と全実行ログの `#ShowOptParameters()` 自動照合を強制する。
   - ローダスレッドによる NUMA ページ偏りを防ぐため、各実行の `cpu_cap` が使用するアクティブ NUMA ノード集合 $0\dots (\lceil\text{cpu\_cap}/24\rceil - 1)$ に対し、1 ノード時（`cpu_cap=12`）は `numactl --membind=0`、複数ノード時（`cpu_cap=48` は `0,1`、`cpu_cap=96` は `0,1,2,3`）は `numactl --interleave=0..<K>` を全 32 設計で統一適用し、ワーカースレッドのコア固定はバイナリ内の `-cpu_cap`（`thid % cpu_cap`）で行う。
   - `record_baseline_features=true` は特徴量計測用 `none` ビルドの専用実行にのみ付与し、32 設計の目的変数測定では常に `false` を強制する。
