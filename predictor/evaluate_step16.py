#!/usr/bin/env python3
"""Step 16: frozen evaluation of the Step 14 predictor on the Step 15 measurements.

NO re-training happens here: every model is rebuilt from frozen_model.json.

  python3 predictor/evaluate_step16.py STEP13_RUNS_CSV STEP15_RUNS_CSV OUT_DIR

Target: y(w, c) = ln TPS(w, c) - ln TPS(w, none), with TPS(w, c) the geometric mean over
repetitions. For the 48 training workloads the `none` reference (and the features) come
from Step 13; for the 24 new workloads they come from that workload's own Step 15 `none` runs.

Compared selectors:
  model  argmax of the frozen model's prediction (none = 0)
  (a)    always none
  (b)    the single combo that was fastest on average on the training workloads (frozen)
  (c)    prior rule: AB if hot_num <= 8 and ((max_ope <= 4 and ronly == 0) or
         (hot_pos == "tail" and ronly <= 50)), else none
  (d)    argmax of the workload-agnostic model (modification flags only, frozen)

Outputs: step16_metrics.json, report_step16.md, predictions_step16.csv, learning_curve.png
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from data import (COMBOS_16, HELD_OUT_4, PHI_OF, TRAIN_12, cell_mean_ln_tps, read_runs, rmse,
                  sha256_file, workload_configs, workload_features)
from models import CONFIG_KEYS, model_from_dict

REPO = Path(__file__).resolve().parent.parent
ALL_16 = tuple(COMBOS_16)
PHI_16 = np.array([PHI_OF[c] for c in ALL_16])
SELECTORS = ("model", "a", "b", "c", "d")
RMSE_REDUCTION_THRESHOLD_PCT = 20.0


def rule_c(cfg: dict) -> str:
    H, K, R = int(cfg["hot_num"]), int(cfg["max_ope"]), int(cfg["hot_ronly_ratio"])
    if H <= 8 and ((K <= 4 and R == 0) or (cfg["hot_pos"] == "tail" and R <= 50)):
        return "AB"
    return "none"


def predict_all(model, feats: dict, wl_ids) -> dict[tuple[str, str], float]:
    """(wl_id, combo) -> predicted y for all 16 combos."""
    X = np.repeat(np.array([feats[w] for w in wl_ids]), len(ALL_16), axis=0)
    pred = model.predict(X, np.tile(PHI_16, (len(wl_ids), 1)))
    return {(w, c): float(pred[i * len(ALL_16) + j]) for i, w in enumerate(wl_ids) for j, c in enumerate(ALL_16)}


class Evaluator:
    def __init__(self, frozen: dict, runs13: list[dict], runs15: list[dict]):
        self.frozen = frozen
        self.train_ids = list(frozen["train_workload_ids"])
        cfg13, cfg15 = workload_configs(runs13), workload_configs(runs15)
        self.new_ids = sorted(w for w in cfg15 if w not in self.train_ids)
        for w in set(cfg13) & set(cfg15):
            if any(cfg13[w][k] != cfg15[w][k] for k in CONFIG_KEYS):
                raise ValueError(f"workload {w}: Step 13 and Step 15 settings differ")
        self.configs = {**{w: {**cfg13[w], "group": "train"} for w in self.train_ids},
                        **{w: cfg15[w] for w in self.new_ids}}

        # ln TPS table. Training workloads: 12 combos (incl. none) from Step 13, hidden 4 from Step 15.
        ln13, ln15 = cell_mean_ln_tps(runs13), cell_mean_ln_tps(runs15)
        self.ln_tps = {}
        for w in self.train_ids:
            for c in ALL_16:
                self.ln_tps[(w, c)] = (ln15 if c in HELD_OUT_4 else ln13).get((w, c))
        for w in self.new_ids:
            for c in ALL_16:
                self.ln_tps[(w, c)] = ln15.get((w, c))
        missing = [k for k, v in self.ln_tps.items() if v is None]
        if missing:
            raise ValueError(f"{len(missing)} cells missing, e.g. {missing[:8]}")
        self.y = {(w, c): v - self.ln_tps[(w, "none")] for (w, c), v in self.ln_tps.items()}

        # Features: `none` runs only (Step 13 for training workloads, Step 15 for new workloads).
        self.feats = {**workload_features(runs13, cfg13, self.train_ids),
                      **workload_features(runs15, cfg15, self.new_ids)}
        all_ids = self.train_ids + self.new_ids
        self.pred = {"model": predict_all(model_from_dict(frozen["final_model"]), self.feats, all_ids),
                     "d": predict_all(model_from_dict(frozen["baseline_d_model"]), self.feats, all_ids)}

    def choice(self, selector: str, w: str, cands: tuple[str, ...]) -> str:
        if selector in ("model", "d"):
            return max(cands, key=lambda c: self.pred[selector][(w, c)])  # first max, canonical order
        return {"a": "none", "b": self.frozen["baseline_b"]["combo"], "c": rule_c(self.configs[w])}[selector]

    def regret_pct(self, w: str, chosen: str, cands: tuple[str, ...]) -> float:
        best = max(self.ln_tps[(w, c)] for c in cands)
        return 100.0 * (1.0 - math.exp(self.ln_tps[(w, chosen)] - best))

    def frame(self, wl_ids, rmse_combos, choice_combos) -> dict:
        """Metrics on wl_ids: prediction error over rmse_combos, selection regret within choice_combos."""
        out = {"n_workloads": len(wl_ids), "rmse_combos": list(rmse_combos), "choice_combos": list(choice_combos)}

        cells = [(w, c) for w in wl_ids for c in rmse_combos if c != "none"]
        n_with_none = len(cells) + (len(wl_ids) if "none" in rmse_combos else 0)
        out["n_cells_non_none"], out["n_cells_with_none"] = len(cells), n_with_none
        for name in ("model", "d"):
            err = np.array([self.pred[name][k] - self.y[k] for k in cells])
            out[f"error_{name}"] = {
                "rmse_non_none": rmse(err), "mae_non_none": float(np.mean(np.abs(err))),
                "rmse_with_none": float(np.sqrt(np.sum(err ** 2) / n_with_none)),
                "mae_with_none": float(np.sum(np.abs(err)) / n_with_none),
            }
        red = 100.0 * (1.0 - out["error_model"]["rmse_non_none"] / out["error_d"]["rmse_non_none"])
        out["rmse_reduction_vs_d_pct"] = red
        out["judge_rmse_reduction_ge_20pct"] = bool(red >= RMSE_REDUCTION_THRESHOLD_PCT)

        cands = tuple(c for c in ALL_16 if c in choice_combos)
        out["regret_pct"], per_wl = {}, {}
        for s in SELECTORS:
            chosen = {w: self.choice(s, w, cands) for w in wl_ids}
            if any(c not in cands for c in chosen.values()):
                out["regret_pct"][s] = None  # this selector's choice lies outside the frame
                continue
            reg = {w: self.regret_pct(w, chosen[w], cands) for w in wl_ids}
            worst = max(wl_ids, key=lambda w: reg[w])
            out["regret_pct"][s] = {"mean": float(np.mean(list(reg.values()))), "max": reg[worst],
                                    "max_wl": worst, "n_optimal": sum(r == 0.0 for r in reg.values())}
            per_wl[s] = (chosen, reg)
        rivals = [out["regret_pct"][s] for s in ("a", "b", "c")]
        out["judge_regret_mean_lt_abc"] = (
            None if any(r is None for r in rivals)
            else bool(all(out["regret_pct"]["model"]["mean"] < r["mean"] for r in rivals)))

        chosen, reg = per_wl["model"]
        out["misses"] = []
        for w in sorted(wl_ids, key=lambda w: -reg[w]):
            if reg[w] > 0.0:
                best = max(cands, key=lambda c: self.ln_tps[(w, c)])
                out["misses"].append({
                    "wl_id": w, "group": self.configs[w]["group"],
                    **{k: self.configs[w][k] for k in CONFIG_KEYS},
                    "chosen": chosen[w], "best": best, "regret_pct": reg[w],
                    "pred_y_chosen": self.pred["model"][(w, chosen[w])], "true_y_chosen": self.y[(w, chosen[w])],
                    "pred_y_best": self.pred["model"][(w, best)], "true_y_best": self.y[(w, best)],
                })
        return out

    def learning_curve(self) -> dict:
        """Test RMSE on the new workloads (non-none cells) of the frozen N = 12 / 24 / 48 models."""
        cells = [(w, c) for w in self.new_ids for c in ALL_16 if c != "none"]

        def test_rmse(model_dict):
            pred = predict_all(model_from_dict(model_dict), self.feats, self.new_ids)
            return rmse([pred[k] - self.y[k] for k in cells])

        out = {}
        for n, draws in self.frozen["learning_curve_models"].items():
            r = [test_rmse(d["model"]) for d in draws]
            rd = [test_rmse(d["baseline_d_model"]) for d in draws]
            out[n] = {"n_models": len(draws),
                      "test_rmse_mean": float(np.mean(r)), "test_rmse_std": float(np.std(r, ddof=1)),
                      "test_rmse_d_mean": float(np.mean(rd)), "test_rmse_d_std": float(np.std(rd, ddof=1)),
                      "test_rmse_per_model": r, "test_rmse_d_per_model": rd}
        n_final = str(len(self.train_ids))
        out[n_final] = {"n_models": 1,
                        "test_rmse_mean": test_rmse(self.frozen["final_model"]), "test_rmse_std": 0.0,
                        "test_rmse_d_mean": test_rmse(self.frozen["baseline_d_model"]), "test_rmse_d_std": 0.0}
        return out


def plot_learning_curve(path: Path, step14: dict, test: dict, n_new: int) -> None:
    """Colour = evaluation set (blue: within-48 holdout, orange: new workloads);
    solid = selected model, dashed + hollow marker = baseline (d)."""
    BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e3e3e3"
    ns = sorted(int(k) for k in test)
    n_final = str(ns[-1])
    hold = lambda key: [step14[str(n)][f"holdout_rmse{key}_mean"] for n in ns[:-1]] + [step14[n_final][f"lowo_rmse{key}"]]
    hold_sd = lambda key: [step14[str(n)][f"holdout_rmse{key}_std"] for n in ns[:-1]] + [0.0]
    tst = lambda key: [test[str(n)][f"test_rmse{key}_mean"] for n in ns]
    tst_sd = lambda key: [test[str(n)][f"test_rmse{key}_std"] for n in ns]
    series = [
        ("Within-48 holdout (Step 14): model", hold(""), hold_sd(""), BLUE, "-", "o", True),
        ("Within-48 holdout (Step 14): baseline (d)", hold("_d"), hold_sd("_d"), BLUE, "--", "o", False),
        (f"New {n_new} workloads (Step 15): model", tst(""), tst_sd(""), ORANGE, "-", "s", True),
        (f"New {n_new} workloads (Step 15): baseline (d)", tst("_d"), tst_sd("_d"), ORANGE, "--", "s", False),
    ]
    fig, ax = plt.subplots(figsize=(7.6, 4.8), dpi=150)
    for label, ymean, ysd, color, ls, marker, is_model in series:
        ax.errorbar(ns, ymean, yerr=ysd, label=label, color=color, linestyle=ls, linewidth=2,
                    marker=marker, markersize=8, markerfacecolor=color if is_model else "white",
                    markeredgecolor=color, markeredgewidth=1.6, capsize=3, elinewidth=1.2)
        if is_model:  # direct label: final value of the two model curves
            ax.annotate(f"{ymean[-1]:.3f}", (ns[-1], ymean[-1]), xytext=(9, 0), textcoords="offset points",
                        va="center", fontsize=9, color=INK)
    ax.set_xscale("log", base=2)
    ax.set_xticks(ns, [str(n) for n in ns])
    ax.set_xticks([], minor=True)
    ax.set_xlim(ns[0] / 1.15, ns[-1] * 1.25)
    ax.set_ylim(bottom=0.0)
    ax.set_xlabel("Number of training workloads", color=INK)
    ax.set_ylabel("RMSE of log speed ratio y(w, c), non-none cells", color=INK)
    ax.set_title("Prediction error vs. number of training workloads", color=INK, loc="left", fontsize=12, pad=46)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=INK2, length=0)
    ax.legend(frameon=False, fontsize=8.5, labelcolor=INK, ncol=2, loc="lower left",
              bbox_to_anchor=(0.0, 1.0), borderaxespad=0.2)  # above the plot area, never over data
    fig.text(0.01, 0.01, f"N = {ns[0]}, {ns[1]}: mean ± SD over the frozen random training subsets. "
             f"Within-48 point at N = {ns[-1]}: leave-one-workload-out CV.", fontsize=7.5, color=INK2)
    fig.tight_layout(rect=(0, 0.035, 1, 1))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


FRAME_LABELS = {
    "new_combos__train48_x_hidden4": "1. 新しい組み合わせ（学習用48種 × 隠した4通り、4通り内で選択）",
    "new_combos__train48_choice_among_16": "1'. 新しい組み合わせ（学習用48種、全16通り統合で選択。誤差は隠した4通り）",
    "new_workloads__all16": "2. 新しいワークロード（新規 × 全16通り）",
    "new_workloads__known12": "2a. 新しいワークロード × 既知12通り",
    "both__new_workloads_x_hidden4": "2b. 両方（新規 × 隠した4通り）",
}


def fmt_regret(r) -> str:
    return "—" if r is None else f"{r['mean']:.2f} / {r['max']:.2f}"


def fmt_judge(j) -> str:
    return "—" if j is None else ("満たす" if j else "満たさない")


def write_report(path: Path, m: dict) -> None:
    L = ["# 手順16 評価報告書（凍結モデルの検証、再学習なし）", "",
         f"- 凍結モデル: `{m['frozen_model']['path']}`（方式 `{m['frozen_model']['selected_model_type']}`、"
         f"sha256 `{m['frozen_model']['sha256'][:16]}…`）",
         f"- 学習用 {m['n_train_workloads']} 種、新規 {m['n_new_workloads']} 種。(b) = `{m['baseline_b_combo']}`",
         f"- 手順13 CSV が凍結時と同一: **{m['integrity']['step13_csv_sha256_match']}**、"
         f"予測コードが凍結時と同一: **{m['integrity']['code_sha256_all_match']}**", ""]
    L += ["## 1. 対数速度比 $y(w,c)$ の予測誤差（非 `none` セルの RMSE）", "",
          "| 枠 | セル数 | RMSE モデル | RMSE (d) | 対(d) 削減率 | 削減率 ≥ 20% |", "|---|---|---|---|---|---|"]
    for key, f in m["frames"].items():
        if key == "new_combos__train48_choice_among_16":
            continue  # same cells as frame 1 (only the selection candidates differ)
        L.append(f"| {f['label']} | {f['n_cells_non_none']} | {f['error_model']['rmse_non_none']:.4f} | "
                 f"{f['error_d']['rmse_non_none']:.4f} | {f['rmse_reduction_vs_d_pct']:+.1f}% | "
                 f"{fmt_judge(f['judge_rmse_reduction_ge_20pct'])} |")
    L += ["", "## 2. 選んだ組み合わせの遅れ（実際の最良に対する %、平均 / 最大）", "",
          "「—」はその選び方の選択肢が枠の候補に含まれないことを示す。", "",
          "| 枠 | モデル | (a) 常になし | (b) 平均最速 | (c) 事前規則 | (d) 改造のみ | 平均が (a)(b)(c) すべてより小 |",
          "|---|---|---|---|---|---|---|"]
    for key, f in m["frames"].items():
        r = f["regret_pct"]
        L.append(f"| {f['label']} | " + " | ".join(fmt_regret(r[s]) for s in SELECTORS)
                 + f" | {fmt_judge(f['judge_regret_mean_lt_abc'])} |")
    L += ["", "## 3. モデルが最良を外したワークロード（全16通りから選択する枠）", ""]
    for key in ("new_workloads__all16", "new_combos__train48_choice_among_16"):
        f = m["frames"][key]
        L += [f"### {f['label']}: {len(f['misses'])} / {f['n_workloads']} 種で外れ", ""]
        if f["misses"]:
            L += ["| wl | group | hot_pos | max_ope | hot_num | ronly | tuple_num | 選択 | 最良 | 遅れ % | "
                  "予測 y(選択) | 実測 y(選択) | 予測 y(最良) | 実測 y(最良) |", "|" + "---|" * 14]
            for x in f["misses"]:
                L.append(f"| {x['wl_id']} | {x['group']} | {x['hot_pos']} | {x['max_ope']} | {x['hot_num']} | "
                         f"{x['hot_ronly_ratio']} | {x['tuple_num']} | {x['chosen']} | {x['best']} | "
                         f"{x['regret_pct']:.2f} | {x['pred_y_chosen']:+.3f} | {x['true_y_chosen']:+.3f} | "
                         f"{x['pred_y_best']:+.3f} | {x['true_y_best']:+.3f} |")
            L.append("")
    L += ["## 4. 学習用の数と誤差（`learning_curve.png`）", "",
          "| 学習用の数 | 48種内の未使用ワークロード（手順14） | 新規ワークロード（手順15） | 新規・(d) |",
          "|---|---|---|---|"]
    s14, lc = m["step14_learning_curve"], m["learning_curve_new_workloads"]
    for n, t in lc.items():
        if "holdout_rmse_mean" in s14[n]:
            within = f"{s14[n]['holdout_rmse_mean']:.4f} ± {s14[n]['holdout_rmse_std']:.4f}"
        else:
            within = f"{s14[n]['lowo_rmse']:.4f}（LOWO-CV）"
        L.append(f"| {n}（{t['n_models']} モデル） | {within} | {t['test_rmse_mean']:.4f} ± {t['test_rmse_std']:.4f} | "
                 f"{t['test_rmse_d_mean']:.4f} ± {t['test_rmse_d_std']:.4f} |")
    L.append("")
    path.write_text("\n".join(L))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step13_csv", type=Path)
    ap.add_argument("step15_csv", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--frozen-model", type=Path, default=REPO / "results/step14_model/frozen_model.json")
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    frozen = json.loads(args.frozen_model.read_text())
    here = Path(__file__).resolve().parent
    code_now = {f: sha256_file(here / f) for f in frozen["code_sha256"]}
    integrity = {
        "step13_csv_sha256_match": sha256_file(args.step13_csv) == frozen["train_csv"]["sha256"],
        "code_sha256_all_match": code_now == frozen["code_sha256"],
        "code_sha256_match": {f: code_now[f] == h for f, h in frozen["code_sha256"].items()},
    }
    if not (integrity["step13_csv_sha256_match"] and integrity["code_sha256_all_match"]):
        print(f"WARNING: inputs or code differ from the frozen state: {integrity}", flush=True)

    ev = Evaluator(frozen, read_runs(args.step13_csv), read_runs(args.step15_csv))
    T, V = ev.train_ids, ev.new_ids
    frames = {
        "new_combos__train48_x_hidden4": ev.frame(T, HELD_OUT_4, HELD_OUT_4),
        "new_combos__train48_choice_among_16": ev.frame(T, HELD_OUT_4, ALL_16),
        "new_workloads__all16": ev.frame(V, ALL_16, ALL_16),
        "new_workloads__known12": ev.frame(V, TRAIN_12, TRAIN_12),
        "both__new_workloads_x_hidden4": ev.frame(V, HELD_OUT_4, HELD_OUT_4),
    }
    for key, f in frames.items():
        f["label"] = FRAME_LABELS[key]
    for g in sorted({ev.configs[w]["group"] for w in V}):
        ids = [w for w in V if ev.configs[w]["group"] == g]
        frames[f"group__{g}__all16"] = {**ev.frame(ids, ALL_16, ALL_16), "label": f"3. 新規グループ `{g}` × 全16通り"}
        frames[f"group__{g}__hidden4"] = {**ev.frame(ids, HELD_OUT_4, HELD_OUT_4),
                                          "label": f"3. 新規グループ `{g}` × 隠した4通り"}

    lc = ev.learning_curve()
    plot_learning_curve(args.out_dir / "learning_curve.png", frozen["step14_learning_curve"], lc, len(V))

    with open(args.out_dir / "predictions_step16.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["wl_id", "group", "is_new_workload", "combo", "is_hidden_combo", "tps_geomean",
                    "y_true", "y_pred_model", "y_pred_d"])
        for wl in T + V:
            for c in ALL_16:
                w.writerow([wl, ev.configs[wl]["group"], int(wl in V), c, int(c in HELD_OUT_4),
                            f"{math.exp(ev.ln_tps[(wl, c)]):.1f}", f"{ev.y[(wl, c)]:.6f}",
                            f"{ev.pred['model'][(wl, c)]:.6f}", f"{ev.pred['d'][(wl, c)]:.6f}"])

    metrics = {
        "frozen_model": {"path": str(args.frozen_model), "sha256": sha256_file(args.frozen_model),
                         "selected_model_type": frozen["selected_model_type"], "created_at": frozen["created_at"]},
        "step13_csv": str(args.step13_csv), "step15_csv": str(args.step15_csv),
        "step15_csv_sha256": sha256_file(args.step15_csv),
        "integrity": integrity,
        "n_train_workloads": len(T), "n_new_workloads": len(V),
        "baseline_b_combo": frozen["baseline_b"]["combo"],
        "rule_c_choices": {w: rule_c(ev.configs[w]) for w in T + V},
        "rmse_reduction_threshold_pct": RMSE_REDUCTION_THRESHOLD_PCT,
        "frames": frames,
        "step14_learning_curve": frozen["step14_learning_curve"],
        "learning_curve_new_workloads": lc,
    }
    (args.out_dir / "step16_metrics.json").write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n")
    write_report(args.out_dir / "report_step16.md", metrics)

    for key, f in frames.items():
        r = f["regret_pct"]
        print(f"{key:40s} RMSE model {f['error_model']['rmse_non_none']:.4f} / d {f['error_d']['rmse_non_none']:.4f} "
              f"({f['rmse_reduction_vs_d_pct']:+.1f}%)  regret mean% " +
              " ".join(f"{s}={'NA' if r[s] is None else format(r[s]['mean'], '.2f')}" for s in SELECTORS), flush=True)
    print(f"wrote {args.out_dir}/step16_metrics.json, report_step16.md, predictions_step16.csv, learning_curve.png")


if __name__ == "__main__":
    main()
