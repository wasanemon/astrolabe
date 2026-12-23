# 手順14 報告書（予測モデルの構築・3モデル比較・学習曲線検証・固定）

- 入力: `/home/wasanemon/project/astrolabe/results/step13_train/step13_runs.csv`（sha256 `bad49921e9f536fd…`）のみ。学習ワークロード 48 種 × 測定済み 12 通り。
- 主指標: **非 `none` セルの対数速度比 $y(w,c)$ の RMSE**。`none` の予測は全モデルで厳密に 0 のため、対 (d) 改善率は `none` 込みでも同一。手順14時点の「none込み」は測定済み 12 通り（非 none 11 通り + none）での値。
- 特徴量（14 個、ワークロード設定値と `none` のみの測定値）: `u_pos`, `hot_before_early_validation`, `log2_max_ope`, `log2_hot_num`, `hot_ronly_frac`, `log10_tuple_num`, `none_mean_ln_tps`, `none_abort_rate`, `none_ln_attempts_per_commit`, `none_hot_write_abort_rate`, `none_hot_read_abort_rate`, `none_ln_first_attempt_ns`, `none_ln_retry_attempt_ns`, `none_ln_cache_speedup`

## 1. モデル選択（48分割 Leave-One-Workload-Out CV、528 予測値）

| モデル | RMSE（非none） | MAE（非none） | RMSE（none込み） | MAE（none込み） | 対(d) RMSE 改善率 |
|---|---|---|---|---|---|
| `ridge_interaction` | 0.2033 | 0.1521 | 0.1946 | 0.1394 | +53.9% |
| `rbf_kernel_ridge` **← 選択** | 0.1585 | 0.1077 | 0.1517 | 0.0987 | +64.1% |
| `small_gbrt` | 0.2839 | 0.2089 | 0.2718 | 0.1915 | +35.6% |
| `workload_agnostic` （比較対象 d） | 0.4410 | 0.3280 | 0.4222 | 0.3007 | +0.0% |

LOWO-CV RMSE 最小の **`rbf_kernel_ridge`** を最終モデル方式として自動選択した。

各分割内で選ばれたハイパーパラメータ（内部 6-fold ワークロード分割、回数）:

- `ridge_interaction`: {"lambda": 0.3} ×34; {"lambda": 1.0} ×14
- `rbf_kernel_ridge`: {"gamma": 0.03, "lambda": 0.01} ×36; {"gamma": 0.03, "lambda": 0.001} ×11; {"gamma": 0.03, "lambda": 0.1} ×1
- `small_gbrt`: {"depth": 3, "learning_rate": 0.08, "n_trees": 240} ×48
- `workload_agnostic`: {"lambda": 1e-06} ×48

組み合わせ別 LOWO-CV RMSE（`rbf_kernel_ridge` / (d)）:

| 組み合わせ | A | B | C | D | AB | AD | BC | CD | ABC | ACD | BCD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `rbf_kernel_ridge` | 0.171 | 0.202 | 0.112 | 0.095 | 0.162 | 0.160 | 0.185 | 0.127 | 0.183 | 0.118 | 0.188 |
| (d) | 0.358 | 0.508 | 0.503 | 0.070 | 0.371 | 0.368 | 0.405 | 0.507 | 0.573 | 0.549 | 0.413 |

## 2. 学習曲線検証（`rbf_kernel_ridge`、乱数シード `2026122314`）

| 学習用の数 | 評価 | RMSE（選択モデル） | RMSE (d) | 対(d) 改善率 |
|---|---|---|---|---|
| 12 | 残り 36 種、10 回平均 ± 標準偏差 | 0.2903 ± 0.0474 | 0.4440 ± 0.0326 | +34.6% |
| 24 | 残り 24 種、10 回平均 ± 標準偏差 | 0.2298 ± 0.0317 | 0.4334 ± 0.0522 | +47.0% |
| 48 | LOWO-CV（各1種未使用 × 48、全体） | 0.1585 | 0.4410 | +64.1% |
| 48 | 10-fold CV（各4〜5種未使用、10 回平均 ± 標準偏差／全体 0.1846） | 0.1693 ± 0.0756 | 0.4268 ± 0.1329 | +60.3% |

標準偏差は 10 回の不偏標準偏差（ddof=1）。48 種すべてで学習した最終モデルには 48 種内の未使用ワークロードが残らないため、N=48 の行は交差検証による推定値である。

## 3. 固定したもの（`frozen_model.json`）

- 最終モデル: `rbf_kernel_ridge`（48 種すべてで学習、選択ハイパーパラメータ `{"gamma": 0.03, "lambda": 0.01}`、学習誤差 RMSE 0.0585）
- (d) 改造の有無のみのモデル（48 種で学習、学習誤差 RMSE 0.4319）
- (b) 学習用 48 種で平均最速の単一組み合わせ: **`none`**（定義: 測定済み 12 通りのうち平均対数速度比 $\overline{y}$ が最大。参考: 速度比の算術平均では `none`、TPS の算術平均では `none`）

  | 組み合わせ | none | A | B | C | D | AB | AD | BC | CD | ABC | ACD | BCD |
  |---|---|---|---|---|---|---|---|---|---|---|---|---|
  | 平均 $y$ | +0.000 | -0.153 | -0.487 | -0.778 | -0.021 | -0.131 | -0.145 | -0.880 | -0.797 | -0.630 | -1.004 | -0.895 |

- 学習曲線用モデル: N=12 × 10 個、N=24 × 10 個（選択モデルと (d)、学習ワークロード ID つき）
- 保存後の再読込検査: 再構成した最終モデルの予測と学習時の予測の最大絶対差 = 0.0e+00
- 所要時間: 112 秒
