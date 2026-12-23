# Stage 2 Checkpoint 2 — Focused Audit (Codex Astra 6.3)

**One blocking issue found.** The frozen models pass integrity and leakage checks. The evaluator can silently accept an incomplete Phase B job.

## 1. Zero leakage and preregistration — PASS

| Check | Result | Evidence |
|---|---|---|
| LOCTO exclusion before fitting, scaling, CV and baseline construction | PASS | `scripts/stage2_predictor.py:581–631,931–950` |
| Instrumented `none` features, payload verification, zero retraining | PASS | `scripts/stage2_predictor.py:168–188,561–572,1047–1050,1144–1225` |
| Standardization, clipping, θ₀, linear and centered RBF ridge | PASS | `scripts/stage2_predictor.py:274–386` |
| 49 + 36 grid points, weighted CV and tie-breaking | PASS | `scripts/stage2_predictor.py:389–450` |
| Baselines, Δ/y RMSE, C₃₂ regret, split-rep regret and paired bootstrap | PASS | `scripts/stage2_predictor.py:671–803,1183–1267` |

Independently recomputed all 850 candidate configurations across five models and two design bases. Maximum CV RMSE discrepancy was below `3.5e-10`.

Both `predict` and `evaluate` rejected tampered payloads.

## 2. Frozen artifact integrity — PASS

| Model | Training workloads | SHA-256 | Exclusion |
|---|---:|---|---|
| `full48` | 48 | PASS | PASS |
| `locto_single_hot` | 36 | PASS | PASS |
| `locto_multi_hot` | 36 | PASS | PASS |
| `locto_zipf_skew` | 36 | PASS | PASS |
| `locto_long_read_mixed` | 36 | PASS | PASS |

All five file hashes, internal payload hashes, Phase A training-data hashes, scaler statistics, selected configurations and baseline trees verified. No validation or real-holdout workload IDs appear in training.

Evidence: `results/stage2_frozen_models/FROZEN_MODELS_SHA256.txt:1–5`, `locto_phase_a_24designs_summary.md:14–18`, `cv_model_selection_summary.json:2492–12164`, `linear_coefficients_full48.tsv:4–19`.

## 3. Phase B PBS and evaluator compatibility — PASS for complete jobs

Verified the manifest check, exact ccbench SHA, single-host placement, CPU/NUMA guards, all 32 flag combinations, `-j 16`, disabled tracing/shared backoff and symbol audit of all 96 binaries.

Evidence: `scripts/sirius_stage2_phase_b_eval.pbs:3–14,59–74,89–108,131–146,179–253`.

An in-memory execution of the PBS Python measurement loop with simulated benchmark output produced all five CSVs and completed `evaluate` successfully.

| CSV | Rows |
|---|---:|
| `synth_train_holdout_target_runs_raw.csv` | 1,440 |
| `synth_val_baseline_features_raw.csv` | 48 |
| `synth_val_target_runs_raw.csv` | 1,536 |
| `holdout_real_baseline_features_raw.csv` | 36 |
| `holdout_real_target_runs_raw.csv` | 1,152 |
| **Total** | **4,212** |

Headers, workload IDs, benchmark labels, B1 `none + AB + HOLDOUT_8`, phase-specific denominators and BoMB L1 diagnostics were compatible.

Evidence: PBS `:425–445,469–579`; predictor `:227–268,1165–1267`.

## 4. Walltime and failure modes — FAIL

### BLOCKER — Incomplete Phase B results silently accepted

**Protocol violation:** `docs/stage2_protocol.md:89–95` requires exactly three repetitions and prohibits evaluation of interrupted jobs.

- PBS `:284,581–583` permits overriding `PHASE_B_REPS` and calculates the expected total from that override.
- Predictor `:168–188` averages feature rows without enforcing three distinct repetitions.
- Predictor `:227–251` accepts any nonempty target cell and averages available repetitions.
- Predictor `:1165–1181` checks workload and design coverage without enforcing repetition completeness.

**Reproduced:** Injecting a timeout at run **4,181**, `B3 S2_R12 AC r3`, correctly stopped the measurement loop and preserved the raw failure log. However, `evaluate` accepted the remaining **4,180 runs**, produced all primary criteria and reported split-repetition regret.

This can invalidate the preregistered evaluation.

**Required correction before freezing:** Enforce `REPS == 3` in the production PBS script and require exactly `{1, 2, 3}` for every expected feature workload and target workload/design cell before evaluation.

### Remaining runtime checks — PASS

- Zero-commit candidates with positive aborts and advancing epochs are retained.
- Nonfinite result abort rates are handled.
- BoMB zero-L1 candidates are retained, while zero-L1 `none` runs are rejected.
- Timeout and nonzero-exit handling preserve measurement logs.

Evidence: PBS `:337–423`.

The actual PBS request is **4 VN × 10 hours = 40 VN-hours maximum**, within the documented `gen` limits. Measurement-only minimum walltime is 5 h 51 min. Actual Sirius runtime and remaining budget were not verified.

---

**Recommendation:** Resolve the repetition-completeness blocker before committing the evaluation code and submitting Phase B. No model or hyperparameter changes are indicated.

Read-only audit completed locally. No repository files were modified and no Sirius jobs were submitted.

**VERDICT: BLOCKING_ISSUES_FOUND**
