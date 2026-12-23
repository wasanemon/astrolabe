# Stage 2 Pre-Phase-B Mechanistic & Frozen-Model Predictions

記録日時（Phase B 測定・投入前固定）: 2026-12-24  
対象凍結モデル: `results/stage2_frozen_models/FROZEN_MODELS_SHA256.txt`（`full48` および `locto_*` 4種）

本書は Phase B（`4,212` 実行：学習48条件のホールドアウト8設計、`synth_val_16`、`TPC-C` 8条件＋`BoMB` 4条件）を Sirius に投入する前に、Phase A の機構知見（[stage2_phase_a_findings.md](file:///home/wasanemon/project/astrolabe/docs/stage2_phase_a_findings.md)）および凍結済みモデル（[linear_coefficients_full48.tsv](file:///home/wasanemon/project/astrolabe/results/stage2_frozen_models/linear_coefficients_full48.tsv)、[locto_phase_a_24designs_summary.md](file:///home/wasanemon/project/astrolabe/results/stage2_frozen_models/locto_phase_a_24designs_summary.md)）から導かれる定性的・機構的予測を事前記録するものである（予測器の数式・重み・判定基準は一切変更しない）。

---

## 1. 隠した8設計組み合わせ（`AD, BE, ACD, ADE, BDE, ABCD, ABCE, ABDE`）への機構予測

1. **`AD`（`C=0, B=0, E=0`）**: `D` の早期検証は `read_set_` サイズ 4 以降のマイルストーンで発火するため、先頭〜序盤のホットキーで生じる `A` の相互先行ロック失敗ライブロック（`multi_hot` 等）は救済できず、高並列 multi-key 条件では `A` と同様の崩壊（$y < -4.605$）が残ると予想される。
2. **`BE`（`B + E`）**: `linear_coefficients_full48.tsv` で `theta0[BE] = +0.253` の正の相互作用が学習された通り、`E`（読み取り側即時中断）が `B`（書き込みロック待機）保持者への `ReadOnly` スピン待機連鎖を断ち切るため、読み取り比率の高い偏り条件（`zipf_skew` `rratio=80%`、`single_hot` `ronly >= 50%`）では `B` 単体より大幅に改善すると予想される。
3. **`ACD`・`ADE`・`ABCE`（`A` と `C`/`E` の組み合わせ）**: Phase A で `AC`（`theta0[AC] = +1.298`）が相互先行ロック・ライブロックを 48/48 条件で解消し、`AE`（`theta0[AE] = +0.320`）が読み取りスピン連鎖を解消したことから、`ACD` は崩壊を起こさず `CD` に近い安定性を示し、`ADE` は低〜中並列（12スレッド Zipf 等）の読み取り連鎖崩壊を `C` なしで緩和すると予想される。一方 `ABCE`・`ABCD`・`ABDE` では `B=1` の `50 μs` 逆順待機タイムアウトが 96 スレッド multi-key 条件で依然ボトルネックになり、`ACDE`/`CDE` を下回ると予想される。
4. **`BDE`**: 長大トランザクション＋読み取り混在では `D` と `E` が `B` の待機連鎖と無駄な後半処理を削るが、96 スレッド 4-NUMA 環境では `B=0` の `CDE`/`DE` の方が低オーバーヘッドであると予想される。

---

## 2. 未知の実ベンチマーク（`holdout_real_12`: `TPC-C` 8条件 ＋ `BoMB` 4条件）へのゼロショット予測

1. **`TPC-C`（`S2_R01..R08`, `wh in {1, 4, 16, 64}`、標準5種混合 vs `NewOrder` 100%）**:
   - **高競合領域（`wh=1, 4`, `48〜96` スレッド：`S2_R01, R02, R05, R06, R07`）**: `Warehouse` / `District` / `Stock` の複数テーブル RMW が集中するため、`none` の `abort_rate`・`conflict_top1_share`・`reader_lock_wait_rate` が高くなる。複数キーへの `ForUpdate` が連鎖するため `A` 単体や `AB` は先行ロック競合・`50 μs` 逆順待機タイムアウトで劣化する一方、**`C` / `CD` / `CDE` / `CE`**（バックオフ＋早期検証＋読み取り側即時中断）が一貫して上位に入り、凍結モデル（`full48` および浅い木 `(c)`）も高競合 `wh=1, 4` で `CD` または `CDE` 系を選択すると予想される。
   - **低競合領域（`wh=16, 64`, `12〜48` スレッド：`S2_R03, R04, R08`）**: `abort_rate` と `conflict_top1_share` が低く、全非崩壊設計の効果 $|y|$ が小さい（`none`, `C`, `D`, `E`, `DE` がほぼ横ばい）。ここで凍結モデルが不要な強介入（`A`/`B` 系）を選ばず低 Regret（数 % 以内）に留まれるかが汎化の鍵となる。
2. **`BoMB`（`S2_R09..R12`、HTAP：長大 `L1` スキャン＋短命 `S1..S4` OLTP 更新）**:
   - `L1`（`UpdateProductCostMaster`）の大規模 Masstree `scan()` により、`none` の `scan_op_share` と `avg_read_set` が合成学習データの外挿領域近くまで大きくなる（標準化後の `[-4, +4]` クリップが効く領域）。
   - 機構的には `scan()` 内部マイルストーン検証を持つ **`D`** と、書き込みロック中の行で長大リーダーをスピンさせない **`E`**（すなわち **`D`, `DE`, `CD`, `CDE`**）が有効または無害である一方、`A`/`AB` は共有マスタ行の昇温ロックと待機タイムアウトで損になると予想される。
   - **予測器の限界が試される点**: Phase A の `locto_long_read_mixed` で見られた通り、学習データ全体で `CD`/`CDE` の平均利得が大きいため、連続回帰モデルが低競合またはスキャン主体の `BoMB` 条件でも `C` 入り（`CD`/`CDE`）を過大評価して `none`/`DE` よりわずかに遅れる（数 %〜十数 % の Regret を出す）可能性がある。これが実際に起きるか、浅い決定木 `(c)` と連続モデル `full48` のどちらが `BoMB` へのゼロショット転移に強いかを Phase B で検証する。
