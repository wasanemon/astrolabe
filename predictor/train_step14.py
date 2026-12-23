#!/usr/bin/env python3
"""Step 14: build, compare (LOWO-CV), learning-curve check and freeze the predictor.

Uses ONLY results/step13_train/step13_runs.csv (48 workloads x 12 combinations).

Primary error metric: RMSE of the log speed ratio y(w, c) = ln TPS(w, c) - ln TPS(w, none)
over all non-`none` cells. RMSE / MAE including `none` are also reported; every model
predicts none as exactly 0, so the improvement (%) over baseline (d) is the same either way.

Outputs (in --out-dir, default results/step14_model/):
  frozen_model.json    final model (48 workloads), baseline (d), baseline (b),
                       and the 10 + 10 learning-curve models (N = 12, 24)
  step14_metrics.json  all numbers
  report_step14.md     short human-readable summary
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from data import (COMBOS_16, HELD_OUT_4, PHI_OF, TRAIN_12, cell_mean_ln_tps, read_runs, rmse,
                  sha256_file, workload_configs, workload_features)
from models import (CANDIDATE_MODELS, FEATURE_NAMES, PHI_NAMES, WorkloadAgnosticModel,
                    model_from_dict)

REPO = Path(__file__).resolve().parent.parent
SEED = 2026122314
LEARNING_CURVE_NS = (12, 24)
N_DRAWS = 10
NON_NONE = tuple(c for c in TRAIN_12 if c != "none")       # the 11 measured non-none combos
PHI_NON_NONE = np.array([PHI_OF[c] for c in NON_NONE])     # (11, 10)
CODE_FILES = ("models.py", "data.py", "train_step14.py", "evaluate_step16.py")


class Dataset:
    """48 workloads: ids, features Xw (n_wl, p), targets Y (n_wl, 11) in NON_NONE order."""

    def __init__(self, runs_csv: Path):
        runs = read_runs(runs_csv)
        configs = workload_configs(runs)
        self.wl_ids = np.array(sorted(configs))
        self.configs = configs
        self.ln_tps = cell_mean_ln_tps(runs)
        missing = [(w, c) for w in self.wl_ids for c in TRAIN_12 if (w, c) not in self.ln_tps]
        if missing:
            raise ValueError(f"missing cells in {runs_csv}: {missing[:5]} ...")
        feats = workload_features(runs, configs, self.wl_ids)
        self.Xw = np.array([feats[w] for w in self.wl_ids])
        self.Y = np.array([[self.ln_tps[(w, c)] - self.ln_tps[(w, "none")] for c in NON_NONE]
                           for w in self.wl_ids])

    def samples(self, idx):
        """Cell-level arrays (X, Phi, y, groups) for the workloads in idx."""
        idx = np.asarray(idx)
        k = len(NON_NONE)
        return (np.repeat(self.Xw[idx], k, axis=0), np.tile(PHI_NON_NONE, (len(idx), 1)),
                self.Y[idx].ravel(), np.repeat(self.wl_ids[idx], k))


def fit(cls, ds: Dataset, train_idx):
    return cls().fit(*ds.samples(train_idx))


def errors(model, ds: Dataset, idx) -> np.ndarray:
    """prediction - truth, shape (len(idx), 11)."""
    X, Phi, y, _ = ds.samples(idx)
    return (model.predict(X, Phi) - y).reshape(len(idx), len(NON_NONE))


def error_summary(err: np.ndarray) -> dict:
    """err: (n_wl, 11) over non-none cells; the none cell of each workload has error 0."""
    n_non_none, n_with_none = err.size, err.size + err.shape[0]
    return {
        "rmse_non_none": rmse(err),
        "mae_non_none": float(np.mean(np.abs(err))),
        "rmse_with_none": float(np.sqrt(np.sum(err ** 2) / n_with_none)),
        "mae_with_none": float(np.sum(np.abs(err)) / n_with_none),
        "n_cells_non_none": n_non_none,
        "n_cells_with_none": n_with_none,
    }


def improvement_pct(value: float, baseline: float) -> float:
    return 100.0 * (1.0 - value / baseline)


def cross_validate(cls, ds: Dataset, test_folds: list[np.ndarray]):
    """Fit on all workloads outside each fold, predict the fold. Returns (err (48, 11), selected[])."""
    n = len(ds.wl_ids)
    err = np.full((n, len(NON_NONE)), np.nan)
    selected = []
    for test_idx in test_folds:
        train_idx = np.setdiff1d(np.arange(n), test_idx)
        model = fit(cls, ds, train_idx)
        err[test_idx] = errors(model, ds, test_idx)
        selected.append(model.selected)
    assert not np.isnan(err).any()
    return err, selected


def count_selected(selected: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for s in selected:
        key = json.dumps(s, sort_keys=True)
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


def learning_curve(cls, ds: Dataset, n_train: int) -> dict:
    """N_DRAWS random training subsets of size n_train; test on the remaining workloads."""
    rng = np.random.default_rng([SEED, n_train])
    n = len(ds.wl_ids)
    draws = []
    for rep in range(N_DRAWS):
        train_idx = np.sort(rng.choice(n, size=n_train, replace=False))
        test_idx = np.setdiff1d(np.arange(n), train_idx)
        model, model_d = fit(cls, ds, train_idx), fit(WorkloadAgnosticModel, ds, train_idx)
        draws.append({
            "rep": rep,
            "train_wl_ids": ds.wl_ids[train_idx].tolist(),
            "n_test_cells": int(len(test_idx) * len(NON_NONE)),
            "holdout_rmse": rmse(errors(model, ds, test_idx)),
            "holdout_rmse_d": rmse(errors(model_d, ds, test_idx)),
            "selected": model.selected,
            "model": model.to_dict(),
            "baseline_d_model": model_d.to_dict(),
        })
    r, rd = [d["holdout_rmse"] for d in draws], [d["holdout_rmse_d"] for d in draws]
    summary = {
        "n_train": n_train, "n_draws": N_DRAWS,
        "holdout_rmse_mean": float(np.mean(r)), "holdout_rmse_std": float(np.std(r, ddof=1)),
        "holdout_rmse_d_mean": float(np.mean(rd)), "holdout_rmse_d_std": float(np.std(rd, ddof=1)),
        "holdout_rmse_per_draw": r, "holdout_rmse_d_per_draw": rd,
    }
    return {"summary": summary, "draws": draws}


def baseline_b(ds: Dataset) -> dict:
    """(b): the single combination (of the 12 measured, incl. none) with the fastest
    average speed over the 48 training workloads. Primary definition: highest mean log
    speed ratio y (= highest geometric-mean speed relative to none). Two arithmetic
    variants are recorded so that any disagreement is visible."""
    mean_y = {"none": 0.0, **{c: float(ds.Y[:, j].mean()) for j, c in enumerate(NON_NONE)}}
    mean_ratio = {"none": 1.0, **{c: float(np.exp(ds.Y[:, j]).mean()) for j, c in enumerate(NON_NONE)}}
    mean_tps = {c: float(np.mean([np.exp(ds.ln_tps[(w, c)]) for w in ds.wl_ids])) for c in TRAIN_12}
    best = lambda d: max(TRAIN_12, key=lambda c: d[c])  # first maximum in canonical order
    return {
        "combo": best(mean_y),
        "definition": "argmax over the 12 measured combos of mean_w y(w, c) on the 48 training workloads",
        "mean_log_ratio_by_combo": mean_y,
        "alt_argmax_mean_speed_ratio": best(mean_ratio), "mean_speed_ratio_by_combo": mean_ratio,
        "alt_argmax_mean_tps": best(mean_tps), "mean_tps_by_combo": mean_tps,
    }


def write_json_one_key_per_line(path: Path, obj: dict) -> None:
    lines = [f"{json.dumps(k)}: {json.dumps(v, allow_nan=False)}" for k, v in obj.items()]
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n")


def write_report(path: Path, m: dict) -> None:
    lo, sel, lc = m["lowo_cv"], m["selected_model_type"], m["learning_curve"]
    L = ["# 手順14 報告書（予測モデルの構築・3モデル比較・学習曲線検証・固定）", ""]
    L += [f"- 入力: `{m['train_csv']['path']}`（sha256 `{m['train_csv']['sha256'][:16]}…`）のみ。"
          f"学習ワークロード {m['n_workloads']} 種 × 測定済み {len(TRAIN_12)} 通り。",
          "- 主指標: **非 `none` セルの対数速度比 $y(w,c)$ の RMSE**。"
          "`none` の予測は全モデルで厳密に 0 のため、対 (d) 改善率は `none` 込みでも同一。"
          "手順14時点の「none込み」は測定済み 12 通り（非 none 11 通り + none）での値。",
          f"- 特徴量（{len(FEATURE_NAMES)} 個、ワークロード設定値と `none` のみの測定値）: "
          + ", ".join(f"`{n}`" for n in FEATURE_NAMES), ""]
    L += ["## 1. モデル選択（48分割 Leave-One-Workload-Out CV、528 予測値）", "",
          "| モデル | RMSE（非none） | MAE（非none） | RMSE（none込み） | MAE（none込み） | 対(d) RMSE 改善率 |",
          "|---|---|---|---|---|---|"]
    for name, r in lo.items():
        mark = " **← 選択**" if name == sel else (" （比較対象 d）" if name == "workload_agnostic" else "")
        L.append(f"| `{name}`{mark} | {r['rmse_non_none']:.4f} | {r['mae_non_none']:.4f} | "
                 f"{r['rmse_with_none']:.4f} | {r['mae_with_none']:.4f} | {r['improvement_vs_d_pct']:+.1f}% |")
    L += ["", f"LOWO-CV RMSE 最小の **`{sel}`** を最終モデル方式として自動選択した。", "",
          "各分割内で選ばれたハイパーパラメータ（内部 6-fold ワークロード分割、回数）:", ""]
    for name, r in lo.items():
        L.append(f"- `{name}`: " + "; ".join(f"{k} ×{v}" for k, v in r["selected_counts"].items()))
    L += ["", f"組み合わせ別 LOWO-CV RMSE（`{sel}` / (d)）:", "",
          "| 組み合わせ | " + " | ".join(NON_NONE) + " |", "|---|" + "---|" * len(NON_NONE),
          f"| `{sel}` | " + " | ".join(f"{lo[sel]['rmse_by_combo'][c]:.3f}" for c in NON_NONE) + " |",
          "| (d) | " + " | ".join(f"{lo['workload_agnostic']['rmse_by_combo'][c]:.3f}" for c in NON_NONE) + " |",
          ""]
    L += [f"## 2. 学習曲線検証（`{sel}`、乱数シード `{SEED}`）", "",
          "| 学習用の数 | 評価 | RMSE（選択モデル） | RMSE (d) | 対(d) 改善率 |", "|---|---|---|---|---|"]
    for n in LEARNING_CURVE_NS:
        s = lc[str(n)]
        L.append(f"| {n} | 残り {m['n_workloads'] - n} 種、{N_DRAWS} 回平均 ± 標準偏差 | "
                 f"{s['holdout_rmse_mean']:.4f} ± {s['holdout_rmse_std']:.4f} | "
                 f"{s['holdout_rmse_d_mean']:.4f} ± {s['holdout_rmse_d_std']:.4f} | "
                 f"{improvement_pct(s['holdout_rmse_mean'], s['holdout_rmse_d_mean']):+.1f}% |")
    s, kf, kfd = lc["48"], lc["48"]["kfold10"], lc["48"]["kfold10_d"]
    L += [f"| 48 | LOWO-CV（各1種未使用 × 48、全体） | {s['lowo_rmse']:.4f} | {s['lowo_rmse_d']:.4f} | "
          f"{improvement_pct(s['lowo_rmse'], s['lowo_rmse_d']):+.1f}% |",
          f"| 48 | 10-fold CV（各4〜5種未使用、10 回平均 ± 標準偏差／全体 {kf['pooled_rmse']:.4f}） | "
          f"{kf['fold_rmse_mean']:.4f} ± {kf['fold_rmse_std']:.4f} | "
          f"{kfd['fold_rmse_mean']:.4f} ± {kfd['fold_rmse_std']:.4f} | "
          f"{improvement_pct(kf['fold_rmse_mean'], kfd['fold_rmse_mean']):+.1f}% |", "",
          "標準偏差は 10 回の不偏標準偏差（ddof=1）。48 種すべてで学習した最終モデルには 48 種内の"
          "未使用ワークロードが残らないため、N=48 の行は交差検証による推定値である。", ""]
    b, fm = m["baseline_b"], m["final_model"]
    L += ["## 3. 固定したもの（`frozen_model.json`）", "",
          f"- 最終モデル: `{sel}`（48 種すべてで学習、選択ハイパーパラメータ `{json.dumps(fm['selected'])}`、"
          f"学習誤差 RMSE {fm['train_rmse']:.4f}）",
          f"- (d) 改造の有無のみのモデル（48 種で学習、学習誤差 RMSE {m['baseline_d']['train_rmse']:.4f}）",
          f"- (b) 学習用 48 種で平均最速の単一組み合わせ: **`{b['combo']}`**"
          f"（定義: 測定済み 12 通りのうち平均対数速度比 $\\overline{{y}}$ が最大。"
          f"参考: 速度比の算術平均では `{b['alt_argmax_mean_speed_ratio']}`、"
          f"TPS の算術平均では `{b['alt_argmax_mean_tps']}`）",
          "",
          "  | 組み合わせ | " + " | ".join(TRAIN_12) + " |", "  |---|" + "---|" * len(TRAIN_12),
          "  | 平均 $y$ | " + " | ".join(f"{b['mean_log_ratio_by_combo'][c]:+.3f}" for c in TRAIN_12) + " |",
          "",
          f"- 学習曲線用モデル: N=12 × {N_DRAWS} 個、N=24 × {N_DRAWS} 個（選択モデルと (d)、学習ワークロード ID つき）",
          f"- 保存後の再読込検査: 再構成した最終モデルの予測と学習時の予測の最大絶対差 = "
          f"{m['frozen_roundtrip_max_abs_diff']:.1e}",
          f"- 所要時間: {m['elapsed_sec']:.0f} 秒", ""]
    path.write_text("\n".join(L))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs-csv", type=Path, default=REPO / "results/step13_train/step13_runs.csv")
    ap.add_argument("--out-dir", type=Path, default=REPO / "results/step14_model")
    args = ap.parse_args()
    t0 = time.monotonic()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    ds = Dataset(args.runs_csv)
    n = len(ds.wl_ids)
    print(f"loaded {n} workloads x {len(TRAIN_12)} combos; features p={ds.Xw.shape[1]}", flush=True)

    # ---- 1. model selection: 48-fold Leave-One-Workload-Out CV -------------------------
    lowo_folds = [np.array([i]) for i in range(n)]
    lowo = {}
    for cls in CANDIDATE_MODELS + (WorkloadAgnosticModel,):
        t = time.monotonic()
        err, selected = cross_validate(cls, ds, lowo_folds)
        lowo[cls.name] = {**error_summary(err), "selected_counts": count_selected(selected),
                          "rmse_by_combo": {c: rmse(err[:, j]) for j, c in enumerate(NON_NONE)},
                          "rmse_by_workload": {w: rmse(err[i]) for i, w in enumerate(ds.wl_ids)}}
        print(f"LOWO-CV {cls.name:20s} RMSE(non-none)={lowo[cls.name]['rmse_non_none']:.4f} "
              f"({time.monotonic() - t:.0f}s)", flush=True)
    rmse_d = lowo[WorkloadAgnosticModel.name]["rmse_non_none"]
    for r in lowo.values():
        r["improvement_vs_d_pct"] = improvement_pct(r["rmse_non_none"], rmse_d)
        r["improvement_vs_d_pct_with_none"] = improvement_pct(
            r["rmse_with_none"], lowo[WorkloadAgnosticModel.name]["rmse_with_none"])
    best_cls = min(CANDIDATE_MODELS, key=lambda c: lowo[c.name]["rmse_non_none"])
    print(f"selected: {best_cls.name}", flush=True)

    # ---- 2. learning curve: N = 12, 24 (10 random draws each), N = 48 (CV) --------------
    lc = {str(k): learning_curve(best_cls, ds, k) for k in LEARNING_CURVE_NS}
    for k in LEARNING_CURVE_NS:
        s = lc[str(k)]["summary"]
        print(f"N={k}: holdout RMSE {s['holdout_rmse_mean']:.4f} +- {s['holdout_rmse_std']:.4f} "
              f"(d: {s['holdout_rmse_d_mean']:.4f})", flush=True)

    kfold_folds = np.array_split(np.random.default_rng([SEED, 10]).permutation(n), 10)
    kfold = {}
    for cls in (best_cls, WorkloadAgnosticModel):
        err, _ = cross_validate(cls, ds, kfold_folds)
        fold_rmse = [rmse(err[f]) for f in kfold_folds]
        kfold[cls.name] = {"fold_rmse_mean": float(np.mean(fold_rmse)),
                           "fold_rmse_std": float(np.std(fold_rmse, ddof=1)),
                           "fold_rmse": fold_rmse, "pooled_rmse": rmse(err),
                           "fold_test_wl_ids": [ds.wl_ids[f].tolist() for f in kfold_folds]}
    lc48 = {"lowo_rmse": lowo[best_cls.name]["rmse_non_none"], "lowo_rmse_d": rmse_d,
            "kfold10": kfold[best_cls.name], "kfold10_d": kfold[WorkloadAgnosticModel.name]}
    print(f"N=48: LOWO RMSE {lc48['lowo_rmse']:.4f}, 10-fold mean "
          f"{lc48['kfold10']['fold_rmse_mean']:.4f}", flush=True)

    # ---- 3. final models on all 48 workloads, freeze --------------------------------------
    all_idx = np.arange(n)
    final, final_d = fit(best_cls, ds, all_idx), fit(WorkloadAgnosticModel, ds, all_idx)
    b = baseline_b(ds)
    lc_summary = {**{str(k): lc[str(k)]["summary"] for k in LEARNING_CURVE_NS}, "48": lc48}
    here = Path(__file__).resolve().parent
    frozen = {
        "format_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": SEED,
        "primary_metric": "RMSE of y(w,c) = ln TPS(w,c) - ln TPS(w,none) over non-none cells",
        "train_csv": {"path": str(args.runs_csv), "sha256": sha256_file(args.runs_csv)},
        "code_sha256": {f: sha256_file(here / f) for f in CODE_FILES},
        "feature_names": list(FEATURE_NAMES),
        "phi_names": list(PHI_NAMES),
        "combos_16": COMBOS_16,
        "train_combos_12": list(TRAIN_12),
        "held_out_4": list(HELD_OUT_4),
        "train_workload_ids": ds.wl_ids.tolist(),
        "selected_model_type": best_cls.name,
        "lowo_cv_rmse_non_none": {k: v["rmse_non_none"] for k, v in lowo.items()},
        "step14_learning_curve": lc_summary,
        "baseline_b": b,
        "final_model": final.to_dict(),
        "baseline_d_model": final_d.to_dict(),
        "learning_curve_models": {
            str(k): [{key: d[key] for key in ("rep", "train_wl_ids", "holdout_rmse", "holdout_rmse_d",
                                               "model", "baseline_d_model")}
                     for d in lc[str(k)]["draws"]]
            for k in LEARNING_CURVE_NS
        },
    }
    frozen_path = args.out_dir / "frozen_model.json"
    write_json_one_key_per_line(frozen_path, frozen)

    # Reload check: the model rebuilt from the file must reproduce the in-memory predictions.
    reloaded = model_from_dict(json.loads(frozen_path.read_text())["final_model"])
    roundtrip_diff = float(np.max(np.abs(errors(reloaded, ds, all_idx) - errors(final, ds, all_idx))))
    assert roundtrip_diff < 1e-12, roundtrip_diff

    metrics = {
        "seed": SEED,
        "train_csv": frozen["train_csv"],
        "n_workloads": n,
        "non_none_combos": list(NON_NONE),
        "primary_metric": frozen["primary_metric"],
        "lowo_cv": lowo,
        "selected_model_type": best_cls.name,
        "learning_curve": lc_summary,
        "learning_curve_draws": {
            str(k): [{key: d[key] for key in ("rep", "train_wl_ids", "n_test_cells", "holdout_rmse",
                                               "holdout_rmse_d", "selected")}
                     for d in lc[str(k)]["draws"]]
            for k in LEARNING_CURVE_NS
        },
        "final_model": {"model_type": best_cls.name, "selected": final.selected,
                        "inner_cv_rmse": final.inner_cv_rmse,
                        "train_rmse": rmse(errors(final, ds, all_idx))},
        "baseline_d": {"beta": dict(zip(PHI_NAMES, final_d.beta.tolist())),
                       "train_rmse": rmse(errors(final_d, ds, all_idx))},
        "baseline_b": b,
        "frozen_roundtrip_max_abs_diff": roundtrip_diff,
        "elapsed_sec": time.monotonic() - t0,
    }
    (args.out_dir / "step14_metrics.json").write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n")
    write_report(args.out_dir / "report_step14.md", metrics)
    print(f"wrote {frozen_path}, step14_metrics.json, report_step14.md "
          f"({metrics['elapsed_sec']:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
