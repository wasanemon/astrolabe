#!/usr/bin/env python3
"""Independent Auditor zero-leakage and integrity checker for Step 14 frozen predictor."""

from __future__ import annotations

import copy
import csv
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "predictor"))

import data as pdata  # noqa: E402
import evaluate_step16 as peval  # noqa: E402
import models as pmodels  # noqa: E402


def main() -> None:
    pred_dir = REPO / "predictor"
    s13_csv = REPO / "results/step13_train/step13_runs.csv"
    s14_dir = REPO / "results/step14_model"
    frozen_path = s14_dir / "frozen_model.json"
    metrics_path = s14_dir / "step14_metrics.json"
    val_wl_csv = REPO / "workloads/step15_val_24.csv"

    assert frozen_path.is_file(), f"Missing {frozen_path}"
    assert metrics_path.is_file(), f"Missing {metrics_path}"

    # 1. Static source-code audit
    train_src = (pred_dir / "train_step14.py").read_text()
    assert "step15" not in train_src.lower(), "LEAK: train_step14.py mentions step15!"
    for fn in ("models.py", "data.py", "train_step14.py", "evaluate_step16.py"):
        src = (pred_dir / fn).read_text()
        assert "import sklearn" not in src and "from sklearn" not in src, f"Forbidden sklearn import in {fn}"

    frozen = json.loads(frozen_path.read_text())
    metrics = json.loads(metrics_path.read_text())

    assert pdata.sha256_file(s13_csv) == frozen["train_csv"]["sha256"], "Step 13 CSV SHA256 mismatch!"
    for fn, expected_sha in frozen["code_sha256"].items():
        actual_sha = pdata.sha256_file(pred_dir / fn)
        assert actual_sha == expected_sha, f"Code SHA256 mismatch on {fn}: {actual_sha} != {expected_sha}"
    print("[CHECK 1 PASS] Static code audit & SHA256 freeze hashes verified.")

    # 2. Direct API leak guard check
    runs13 = pdata.read_runs(s13_csv)
    cfg13 = pdata.workload_configs(runs13)
    ab_rows = [r for r in runs13 if r["wl_id"] == "T01" and r["variant"] == "AB"]
    caught = False
    try:
        pmodels.build_workload_feature_dict(cfg13["T01"], ab_rows)
    except ValueError:
        caught = True
    assert caught, "LEAK: build_workload_feature_dict did NOT reject non-none row!"
    print("[CHECK 2 PASS] build_workload_feature_dict explicitly rejects non-none rows.")

    # 3. Dynamic non-none poisoning zero-leakage test across all 72 workloads x 16 combos
    val_wls = list(csv.DictReader(val_wl_csv.open()))
    synth_clean = []
    # Build synthetic Step 15 rows: 48 train x 4 held-out + 24 val x 16 combos
    for w in sorted(cfg13):
        c = cfg13[w]
        for var in pdata.HELD_OUT_4:
            a, b, cf, d = pdata.COMBOS_16[var]
            for rep in (1, 2):
                synth_clean.append({
                    "wl_id": w, "group": "train_48",
                    "hot_pos": c["hot_pos"], "max_ope": c["max_ope"], "hot_num": c["hot_num"],
                    "hot_ronly_ratio": c["hot_ronly_ratio"], "tuple_num": c["tuple_num"],
                    "variant": var, "flag_A": str(a), "flag_B": str(b), "flag_C": str(cf), "flag_D": str(d),
                    "rep": str(rep), "tps": "500000", "abort_rate": "0.2500",
                    "hot_write_abort_rate": "0.3000", "hot_read_abort_rate": "0.2000",
                    "first_attempt_avg_ns": "NA", "retry_attempt_avg_ns": "NA",
                })
    for idx, w in enumerate(val_wls):
        for var, (a, b, cf, d) in pdata.COMBOS_16.items():
            is_none = (var == "none")
            for rep in (1, 2):
                synth_clean.append({
                    "wl_id": w["wl_id"], "group": w["group"],
                    "hot_pos": w["hot_pos"], "max_ope": w["max_ope"], "hot_num": w["hot_num"],
                    "hot_ronly_ratio": w["hot_ronly_ratio"], "tuple_num": w["tuple_num"],
                    "variant": var, "flag_A": str(a), "flag_B": str(b), "flag_C": str(cf), "flag_D": str(d),
                    "rep": str(rep),
                    "tps": str(400000 + 10000 * idx + 1000 * rep),
                    "abort_rate": "0.4200",
                    "hot_write_abort_rate": "0.5000",
                    "hot_read_abort_rate": "NA" if int(w["hot_ronly_ratio"]) == 0 else "0.3500",
                    "first_attempt_avg_ns": "12000.00" if is_none else "NA",
                    "retry_attempt_avg_ns": "6500.00" if is_none else "NA",
                })

    synth_poisoned = copy.deepcopy(synth_clean)
    runs13_poisoned = copy.deepcopy(runs13)
    for row_list in (synth_poisoned, runs13_poisoned):
        for r in row_list:
            if r["variant"] != "none":
                r["tps"] = str(float(r["tps"]) * 777.0 + 12345.0)
                r["abort_rate"] = "0.9999"
                r["hot_write_abort_rate"] = "0.9999"
                if r["hot_read_abort_rate"] != "NA":
                    r["hot_read_abort_rate"] = "0.9999"

    ev_clean = peval.Evaluator(frozen, runs13, synth_clean)
    ev_poison = peval.Evaluator(frozen, runs13_poisoned, synth_poisoned)

    max_feat_diff = max(
        float(np.max(np.abs(ev_clean.feats[w] - ev_poison.feats[w])))
        for w in ev_clean.feats
    )
    assert max_feat_diff == 0.0, f"LEAK: features changed by {max_feat_diff} when non-none rows were poisoned!"

    for sel in ("model", "d"):
        max_pred_diff = max(
            abs(ev_clean.pred[sel][k] - ev_poison.pred[sel][k])
            for k in ev_clean.pred[sel]
        )
        assert max_pred_diff == 0.0, f"LEAK: {sel} predictions changed by {max_pred_diff}!"
        for w in ev_clean.train_ids + ev_clean.new_ids:
            assert ev_clean.pred[sel][(w, "none")] == 0.0, f"Non-zero prediction on none for {w}!"
    print("[CHECK 3 PASS] Dynamic non-none poisoning test passed (max_diff == 0.0 across 1,152 cells, none == 0.0).")

    # 4. Model selection & learning-curve split audit
    lowo = metrics["lowo_cv"]
    cand_rmses = {k: lowo[k]["rmse_non_none"] for k in ("ridge_interaction", "rbf_kernel_ridge", "small_gbrt")}
    expected_winner = min(cand_rmses, key=cand_rmses.get)
    assert frozen["selected_model_type"] == expected_winner, (
        f"Selected {frozen['selected_model_type']} != argmin LOWO-CV {expected_winner}: {cand_rmses}"
    )

    all_48 = set(frozen["train_workload_ids"])
    assert len(all_48) == 48
    for n_str, expected_n in (("12", 12), ("24", 24)):
        draws = frozen["learning_curve_models"][n_str]
        assert len(draws) == 10, f"Expected 10 draws for N={n_str}, got {len(draws)}"
        seen_sets = set()
        for d in draws:
            tr_set = frozenset(d["train_wl_ids"])
            assert len(tr_set) == expected_n and tr_set.issubset(all_48)
            seen_sets.add(tr_set)
            # Verify serialized sub-model roundtrips cleanly
            _ = pmodels.model_from_dict(d["model"])
        assert len(seen_sets) == 10, f"Duplicate random draws in N={n_str}"

    print(f"[CHECK 4 PASS] LOWO-CV winner '{expected_winner}' ({cand_rmses}) and 10+10 frozen learning-curve models verified.")
    print("[AUDIT PASS] Step 14 predictor passed all static and dynamic zero-leakage & integrity checks.")


if __name__ == "__main__":
    main()
