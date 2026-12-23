# Astrolabe 段階2（RQ3 本検証）事前登録実験計画書

事前登録日: 2026-12-23（段階2の本測定・モデル学習開始前に固定）  
準拠文書: [docs/astrolabe.md](./astrolabe.md), [AGENTS.md](../AGENTS.md)  
外部設計監査: [astra63_stage2_audit.md](../results/stage2_design_audit/astra63_stage2_audit.md), [fable52_stage2_audit.md](../results/stage2_design_audit/fable52_stage2_audit.md)

---

## 1. 段階2の目的と検証する問い（RQ3）

段階1（手順1〜16、[docs/stage1_report.md](./stage1_report.md)）では、拡張 YCSB 単一ホット行ワークロード（24 スレッド固定、4 改造・16 通り）において、設計変更効果の符号反転機構（RQ2）を実証し、同族ワークロード内の未知設定・未知組み合わせで予測が成立すること（結果 B）を確認した。

段階2では、段階1の限界であった「YCSB 専用フラグへの依存」「単一競合型」「固定スレッド数（CPU 非飽和）」をすべて撤廃し、**スキーマ非依存の汎用 5 設計変更（32 通り）** と **`none` 実行時競合プロファイルのみからなる汎用特徴量** を用いて、次の **「未知」の 3 段階 × 一般化の 3 軸** を検証する。

1. **未知の段階 I（同族パラメータ外挿）**: 合成 4 競合型の未知設定 16 種（[stage2_synth_val_16.csv](../workloads/stage2_synth_val_16.csv)）
2. **未知の段階 II（競合の型のまるごと除外: Leave-One-Contention-Type-Out, LOCTO）**: 合成 4 競合型（`single_hot`, `multi_hot`, `zipf_skew`, `long_read_mixed`）のうち 1 型を学習から完全に除いた 3 型学習モデルによる、除外した競合型の予測
3. **未知の段階 III（別ベンチマークへのゼロショット転移）**: 学習・ハイパーパラメータ調整に一切使用しない実アプリケーションベンチマーク **`TPC-C`**（8 条件）および **`BoMB`**（HTAP 型部品表ベンチマーク、4 条件）（[stage2_holdout_real_12.csv](../workloads/stage2_holdout_real_12.csv)）

---

## 2. スキーマ非依存の汎用 5 設計変更（32 通り = $\{0,1\}^5$）

土台は CCBench の **Silo** とし、32 通りすべてのビルドで `Tuple` 構造体のメモリレイアウト（`Tidword tidword_` + 64-bit `Epotemp epotemp_` + `TupleBody body_`）を完全同一に保つ。また、段階1の共有適応型 `CCBENCH_BACK_OFF` は全 32 通りで `0`（無効）に固定する。

| 記号 | CMake / コンパイルスイッチ | OFF (`0`: 基準 `none`) | ON (`1`: 変更あり) |
| --- | --- | --- | --- |
| **A** | `SILO_EARLY_LOCK_HOT` (`0`/`1`) | 更新意図宣言を無視し、全読取を楽観的読取＋コミット時ロックで行う | `ReadIntent::ForUpdate` 付きポイント読取のうち、行ごとの動的競合温度 $T_{\text{eff}} \ge \tau$（$\tau = 4$ 競合/epoch）の高温行を読取前に排他ロックする |
| **B** | `NO_WAIT_LOCKING_IN_VALIDATION` (`1`=OFF / `0`=ON) | 書込ロック競合（`A` の先行ロックおよびコミット時 `lockWriteSet()`）で即時中断する | 書込ロック競合時にスピン待機する（カノニカル順序デッドロック防止規則付き） |
| **C** | `SILO_LOCAL_BACKOFF` (`0`/`1`) | 中断後の待機なし | 競合中断時に全ロック解放後、スレッド局所ジッタ付き打ち切り指数バックオフ $t \sim U(0, \min(t_{\max}, t_0 2^k))$（$t_0 = 2\,\mu\text{s},\, t_{\max} = 256\,\mu\text{s}$、コミット時 $k \leftarrow 0$、業務意図ロールバック除外）を行う |
| **D** | `SILO_EARLY_VALIDATION` (`0`/`1`) | 検証はコミット時 `validationPhase()` のみ | `TxExecutor` 内部で `read_set_` 要素数が $4, 8, 16, 32, \dots$（2 の冪）に到達した直後の次操作開始時に、`read_set_` の版（`epoch`/`tid`、自身の先行ロック行を除外、他者 `lock` ビット単独は無視）と範囲走査 `node_map_` の節点版数を早期検証する |
| **E** | `SILO_READER_NO_WAIT` (`0`/`1`) | `read_internal()`（通常読取および `scan`）で他者がロック中の既存行に遭遇した際、ロック解放までスピン待機する（カノニカル順序デッドロック防止規則付き） | `read_internal()` で他者がロック中の既存行に遭遇した際、待機せず即座に中断する（`status_ = aborted`） |

### 2.1 変更仕様の厳密な補足

1. **機械的な更新意図宣言（`ReadIntent::ForUpdate`）**:
   - 同一トランザクション手続き内で、読取直後に同一 `(Storage, key)` に対して無条件に `tx.update()` を発行する Read-Modify-Write ポイント読取のみに機械的に `ReadIntent::ForUpdate` を付与する（拡張 YCSB の `READ_MODIFY_WRITE`、`TPC-C` の `NewOrder::{District, Stock}`・`Payment::{Warehouse, District, Customer}`・`Delivery::{Order, Customer}`、`BoMB` の `UpdateMaterialCostMaster::MaterialCostMaster` および `upsert_item_manufacturing_master`）。それ以外のすべてのポイント読取および `scan()` は既定値 `ReadIntent::ReadOnly` とする。ホットキー判定やテーブル名分岐はワークロード側・CC 側の双方に一切置かない。
   - 先行ロック所有判定は段階1の線形探索 `holdsEarlyLock()` を廃し、`ReadElement` / `WriteElement` の `early_locked_` フラグで $O(1)$ 判定とする。
2. **温度更新規則（`A=1` のみ有効）**:
   - `A=1` において `read_early_lock()`・`lockWriteSet()` でロック競合に遭遇した行、および `validationPhase()`・`earlyValidation()` で版不一致または他者ロックにより失敗した行の `epotemp_` を原子的に加算する（40 ms エポック進行時は経過エポック数 $\Delta e$ に対し `temp >> min(31, \Delta e)` で指数減衰し、上限 `TEMP_MAX = 20`、発火閾値 $\tau = 4$ に固定）。
3. **2層カノニカル順序デッドロック防止規則（`B=1` および `E=0` の共通安全条件）**:
   - 複数ホット行・`TPC-C`・`BoMB` での無言デッドロック（`quit_` までの永久スピン）を防ぎつつ単一行・昇順ロックでの `AB` 待機行列を阻害しないため、現在 `TxExecutor` が保持している全ロック（先行ロックおよび `lockWriteSet()` 取得済み接頭辞）の最大 `(Storage, key)` と要求対象 `(s, key)` を比較する：
     - **順方向待機**（保持ロックなし、または全保持ロック $< (s, key)$）：循環待機が数学的に発生しないため、緊急ウォッチドッグ上限 $5{,}000\,\mu\text{s}$（5 ms）まで待機を許可する。
     - **逆方向待機**（いずれかの保持ロック $\ge (s, key)$）：循環待機の可能性があるため、最大 $50\,\mu\text{s}$ スピンしても解放されなければクリーンに中断し、診断カウンタ `local_wait_timeout_aborts_` を加算する。

---

## 3. 測定前に固定する機構仮説（事前登録予想）

1. **`A`（動的先行ロック）と `B`（書込待機）**:
   - 単一・少数ホット行かつ更新比率が高く順方向アクセス（`single_hot`, `multi_hot[canonical]`）では、`A+B` が無駄な投機実行と再試行を排他待ち行列に変換して大幅な正の効果（超加法的シナジー）を生む。
   - 一方、競合行の読取専用比率が高い条件（`conflict_ReadOnly_share` 大）や長時間の読取・走査トランザクションが混在する条件（`long_read_mixed`, `BoMB`）では、`A` が長時間排他ロックを保持して読取側を阻害し負に反転する。
   - **Agrawal (1987) 型 CPU 資源競合による反転**: 物理コア非飽和（`threads <= cpu_cap`）ではスピン待機 `B=1`（特に `AB`）が得になりやすいが、**CPU 過飽和（`threads=96, cpu_cap=48`）** ではスピン待機スレッドがロック保持者の CPU 時間を奪うため、`B` の利得が縮小または負に反転し、ロック解放後に CPU を譲る `C`（バックオフ）との優劣が入れ替わる。
2. **`C`（スレッド局所指数バックオフ）**:
   - `B=0` の高競合更新下で連続衝突を分散して正に働く一方、`AB` の順方向待機行列が成立している非飽和環境では不要な休止遅延により `A×B×C`（または `A×C`）の負の相互作用を示す。CPU 過飽和や逆方向複数ロック競合（`multi_hot[random]`）では再試行嵐を抑えて正に寄与する。
3. **`D`（冪乗マイルストーン早期検証）**:
   - 短トランザクション（読取数 $\le 4$）では発火せず効果 $\approx 0$、読取数が多いが競合が末尾のみの条件では検証オーバーヘッドで微小な負、**前半でホット行・走査節点を読んだ後に長い読取を続ける条件**（`single_hot[head, ops=32]`, `long_read_mixed`, `TPC-C` `NewOrder`/`StockLevel`, `BoMB` `L1`）では無駄な後半読取を打ち切って正に寄与する。
4. **`E`（読取ロック競合時の即時中断）**:
   - `A=0` ではコミット時のロック保持が極めて短いため、`E=1` は「直後に解放されるロックで即中断する」分だけゼロ〜微小な負となる。
   - `A=1` かつ逆方向複数ロック（`multi_hot[random]`）のように、**読取側自身が先行ロックを保持したまま他者の先行ロック行を読む条件**では、`E=0` の $50\,\mu\text{s}$ 待機が自身の保持ロックを長引かせるのに対し、`E=1` が即座に中断・解放してデッドロック待ち時間を削り正の相互作用（`A×E`）を生む。

---

## 4. 24 学習設計 / 8 未知設計の分割と 2 期物理分離スケジュール

$2^{5-1}$ Resolution V（16 通り）は単独変更 $\Delta(\text{none}, d, W)$ の直接観測が 0 となり 3 次相互作用（`ABC, ABE, ACE`）が 2 次項と完全交絡するため採用しない（外部監査 §3）。代わりに以下の **24 学習設計 / 8 未知設計** に固定する。

- **学習用 24 通り**:
  `none`, `A`, `B`, `C`, `D`, `E`, `AB`, `AC`, `AE`, `BC`, `BD`, `CD`, `CE`, `DE`, `ABC`, `ABD`, `ABE`, `ACE`, `BCD`, `BCE`, `CDE`, `ACDE`, `BCDE`, `ABCDE`
  （2 次モデル計画行列ランク `16/16`、`ABC, ABE, ACE` 追加時ランク `19/19`、残差自由度 `8`、学習内の直接 $\Delta$ 比較対 `46` 本［各変更 9〜10 本］）
- **未知（ホールドアウト）8 通り**:
  `AD`, `BE`, `ACD`, `ADE`, `BDE`, `ABCD`, `ABCE`, `ABDE`
  （学習↔未知の境界 $\Delta$ 比較対 `28` 本、未知設計同士の純粋 $\Delta$ 比較対 `6` 本［全変更 A〜E を網羅］）

### リークを物理的に遮断する 2 期測定スケジュール

1. **第 1 期測定（凍結前・Sirius ジョブ 1）**:
   - [stage2_synth_train_48.csv](../workloads/stage2_synth_train_48.csv)（4 競合型 × 12 種 = 48 種）について、**特徴量計測専用 `none` 実行**（`-record_baseline_features=true`、3 反復）と、**計装オフの目的変数用 24 学習設計**（各 3 反復、反復ごとに 24 通りの順序を独立乱数シャッフル、各 5 秒）のみを測定する。
   - この時点では、未知 8 設計・未知合成 16 種・`TPC-C`・`BoMB` の性能測定データはディスク上に存在しない。
2. **予測器の学習・交差検証・凍結コミット**:
   - 第 1 期データのみを用いてモデル選択を行い、以下 **計 5 個の凍結モデル**（SHA256 ハッシュ付き JSON）と評価コードを Git コミットして固定する（以後一切変更しない）：
     - `frozen_stage2_full48.json`: 合成学習 48 種 × 24 設計すべてで学習した最終モデル（未知設計 8 通り・未知合成 16 種・`TPC-C` 8 条件・`BoMB` 4 条件の評価に使用）
     - `frozen_stage2_locto_<excluded_family>.json`（4 個）: 4 競合型のうち 1 型（12 種）を完全に除外した残り 3 型（36 種 × 24 設計）のみで学習したモデル（除外した競合型の全 32 設計評価に使用）
3. **第 2 期測定（凍結後・Sirius ジョブ 2）**:
   - 学習 48 種の隠した **8 設計**（各 3 反復、各 5 秒）
   - 未知合成 16 種（[stage2_synth_val_16.csv](../workloads/stage2_synth_val_16.csv)）の特徴量用 `none` ＋ 計装オフ **全 32 設計**（各 3 反復、各 5 秒）
   - 実ベンチマーク 12 条件（[stage2_holdout_real_12.csv](../workloads/stage2_holdout_real_12.csv)：`TPC-C` 8 条件 ＋ `BoMB` 4 条件）の特徴量用 `none` ＋ 計装オフ **全 32 設計**（各 3 反復、各 5 秒）
   - 同一ワークロードの全セルは必ず同一物理計算ノード上で測定し、特徴量用 `none` と目的変数分母の `none` は常に別実行とする（共通分母ノイズおよび計装オーバーヘッド混入の排除）。

---

## 5. ベンチマーク非依存の特徴量・候補モデル・評価基準

### 5.1 予測入力特徴量 $\mathbf{z}(W)$（計 20 次元、ベンチマーク固有設定値ゼロ）

`YCSB`・`TPC-C`・`BoMB` のいずれでも全く同一の `TxExecutor` 実行時プロファイラ（`-record_baseline_features=true` 指定の `none` 専用実行）とハードウェア環境設定のみから抽出する：

- **環境特徴量（3 個）**:
  1. `log2_threads` = $\log_2(\text{threads})$
  2. `log2_numa_nodes` = $\log_2(\lceil \text{cpu\_cap} / 24 \rceil)$
  3. `oversub_log2` = $\log_2(\text{threads} / \text{cpu\_cap})$
- **`none` 実行時競合プロファイル特徴量（17 個）**:
  4. `abort_rate`（競合中断率）
  5. `log_tps_per_thread`（1 スレッドあたり対数コミット TPS）
  6. `avg_read_set`（$\ln(1 + \overline{|R|}_{\text{commit}})$）
  7. `avg_write_set`（$\ln(1 + \overline{|W|}_{\text{commit}})$）
  8. `write_to_read_ratio`（コミット時 $|W| / (|R| + |W|)$）
  9. `for_update_share`（全読取中の `ReadIntent::ForUpdate` 割合）
  10. `scan_op_share`（全読取中の `scan()` 経由タプル割合）
  11. `abort_share_lock_fail`（競合中断中のコミット時ロック取得失敗割合）
  12. `abort_share_tid_changed`（競合中断中の `validationPhase` 版不一致割合）
  13. `abort_share_val_locked`（競合中断中の `validationPhase` 他者ロック・節点版不一致・未コミット挿入遭遇割合）
  14. `reader_lock_wait_rate`（`read_internal()` でのロック遭遇率）
  15. `avg_abort_ops_work`（中断試行で費やした平均操作数 $\ln(1 + \overline{|R|+|W|}_{\text{abort}})$）
  16. `first_conflict_rel_pos`（検証失敗試行における最古失敗読取のトランザクション内相対位置 $(i_{\text{first}} + 0.5)/|R|$、失敗なし時 $0.5$）
  17. `conflict_readonly_share`（検証失敗タプル中の `ReadIntent::ReadOnly` 割合）
  18. `conflict_top1_share`（スレッド局所 Space-Saving スケッチ統合による最頻競合タプル 1 件の競合占有率）
  19. `conflict_top8_share`（上位 8 競合タプルの競合占有率）
  20. `retry_speedup_ratio`（初回試行と再試行の平均 TSC サイクル比 $\ln(\bar{t}_{\text{first}} / \bar{t}_{\text{retry}})$）

### 5.2 設計基底 $\phi(c)$ と候補予測モデル（最大 3 種、変更別縮小正則化付き）

設計ベクトル $c = (A, B, C, D, E) \in \{0,1\}^5$ に対し、主効果 5 項＋2 次相互作用 10 項＋主要 3 次相互作用 3 項（`ABC`, `ABE`, `ACE`）の計 18 基底 $\phi(c) \in \{0,1\}^{18}$（`none` で $\phi(\text{none}) = \mathbf{0}$、よって $f(W, \text{none}) \equiv 0$）を用いる。段階1で効果の小さい `D` が過学習した教訓（外部監査 §7）を踏まえ、**基底グループごとに独立な正則化強度 $\lambda_g$ を許容する変更別縮小（per-basis-group shrinkage）** を導入する：

1. **`grouped_linear_ridge`**: 各設計基底 $\phi_m(c)$ の重みを $\mathbf{z}(W)$ の線形関数とし、主効果（5 個それぞれ独立の $\lambda_A,\dots,\lambda_E$）・2 次項群（$\lambda_{(2)}$）・3 次項群（$\lambda_{(3)}$）を内部交差検証で縮小（根拠が弱い変更は自動的に特徴非依存平均 `(d)` へ縮小退化する）。
2. **`grouped_rbf_ridge`**: ワークロード特徴空間上の RBF カーネルリッジに基底群重みスケーリング $(s_A,\dots,s_E, s_{(2)}, s_{(3)})$ を導入した非線形カーネルモデル。
3. **`boosted_reg_trees`**: 基底項ごとの浅い勾配ブースティング回帰木（深さ $\le 2$、強い $L_2$ 縮小付き、純 `numpy` 実装）。

第 1 期 48 種の **4 分割 LOCTO 交差検証** と **48 分割 LOWO 交差検証** の平均 $\Delta$-RMSE（主選択基準）によって 1 手法を選び凍結する。

### 5.3 比較ベースラインと評価指標・成功判定基準

- **比較相手**:
  - `(a)` 常に `none`
  - `(b)` 学習データで平均対数速度比が最大の単一組み合わせを常に選択
  - `(c)` **同一の `none` 汎用特徴量 $\mathbf{z}(W)$ から学習データのみで自動構築して凍結した浅い決定木規則**（深さ $\le 3$、人手 YCSB ルールに代わるスキーマ非依存の規則ベースライン）
  - `(d)` **競合特性を使わない設計のみモデル**（$y(W, c) = \boldsymbol{\theta}^\top \phi(c)$、ワークロード特徴量 $\mathbf{z}(W)$ を一切使わない最小二乗／リッジ予測）

- **報告指標**（「未知ワークロード」「未知組み合わせ」「両方」の 3 軸 × 「同族外挿 16 種」「LOCTO 除外競合型」「実ベンチマーク `TPC-C` (8) & `BoMB` (4)」の各区分で算出）:
  1. **主指標 1（個別変更効果の予測誤差）**: 全単一ビット追加対 $(P, P+d)$ にわたる $\Delta(P, d, W) = y(W, P+d) - y(W, P)$ の **$\Delta$-RMSE** および `(d)` に対する削減率（全体および変更 `A〜E` 別）
  2. **主指標 2（対 `none` 速度比の予測誤差）**: $y(W, c) = \ln(\mathrm{TPS}(c, W) / \mathrm{TPS}(\text{none}, W))$ の **$y$-RMSE** および `(d)` に対する削減率
  3. **選択性能指標**: 選んだ組み合わせの実測最良（32 通りオラクル）に対する **平均遅れ（Mean Regret %）**、**最大遅れ（Max Regret %）**、および 32 セル最大値のノイズ上振れバイアスを補正する **実測最良から 2% 以内達成率（Within-2%-of-Oracle Rate）**
  4. **補助指標**: ワークロード内 Spearman 順位相関 $\rho$、および実質効果領域（$|\Delta_{\text{actual}}| \ge 0.05$）での $\Delta$ 符号一致率

- **事前登録する RQ3 検証基準**:
  結果を見てからモデル・特徴量・基準を変更せず、未知合成検証 16 種・LOCTO 除外競合型・実ベンチマーク（`TPC-C` + `BoMB` 12 条件）の各評価区分について以下を判定する：
  - **予測精度基準**: $\Delta$-RMSE および $y$-RMSE が競合特性を使わないモデル `(d)` より有意に小さいこと（特に未知合成検証および LOCTO で **15% 以上の誤差削減**、ゼロショット実ベンチマーク `TPC-C` + `BoMB` で **`(d)` を上回る誤差削減［削減率 $> 0\%$、目標 $\ge 10\%$］**）。
  - **設計選択基準**: 平均遅れ（Mean Regret %）が固定選択 `(a)`, `(b)`, `(d)` のすべてより小さく、浅い決定木規則 `(c)` と同等以下であること。
  - いずれかの区分・変更で基準を満たさない場合は、隠さず「どの競合型・どの変更でなぜ外れたか（例：合成学習に含まれない挿入競合や二次索引走査など）」を特定して報告する。

---

## 6. 正しさの検査規律（ホールドアウト汚染防止を含む）

1. **多表・走査・挿入削除対応ブラックボックス検査器（`checker/check_trace_multitable`）**:
   - 実装を見る前に仕様から作成し、`(Storage, key_hex)` 単位の WW / WR / RW 依存グラフ（DSG）循環検査、RMW `+1` 保存則検査（YCSB）、および `TPC-C` 整合性不変条件（$W\_YTD = \sum D\_YTD$、$D\_NEXT\_O\_ID - 1 = \max O\_ID = \max NO\_O\_ID$ 等）を検査する。
   - 読み取り検証を省いた壊した版（`broken-no-read-validation`）およびファントム／更新消失の負例トレースを確実に検出（`exit=1`）することを単体検証する。
   - 全 32 通り（$\{0,1\}^5$）のビルドについて、拡張 YCSB（複数ホット行含む）・`TPC-C`・`BoMB` の実行トレースを検査器に通し、違反が見つからないことを確認してから測定に進む。
2. **ホールドアウト衛生規律**:
   - ローカル（`cygnus`）での `TPC-C`・`BoMB` 動作確認は、1 秒・少数スレッドでの正しさ検査（合否とクラッシュ有無）のみに限定し、`TPC-C`・`BoMB` の TPS を用いて `A〜E` の定数（$\tau, t_0, t_{\max}$ 等）や予測器を調整することは一切行わない。
   - 性能測定ビルドでは `CCBENCH_TRACE=0` を徹底し、トレースコードがバイナリに含まれないことを検証する。
