# Stage 2 Checkpoint 2 audit: pre-freeze / pre-Phase-B (Claude Fable 5.2)

I found no blocking bug, but this was a read-only static audit: I had no shell, so nothing was executed. Two checks are therefore still open and should be run before committing the freeze:

- **File hashes:** `sha256sum -c FROZEN_MODELS_SHA256.txt` was not recomputed.
- **Leak script:** `audit/verify_stage2_predictor_no_leak.py` was not run, and I found no recorded run of it in the repo. It also only poisons 2 of the 4 families (`zipf_skew`, `multi_hot`).

## Q1. Leakage and pre-registration match — PASS (by code reading)

- **LOCTO isolation:** the excluded family is dropped before any array is built (`scripts/stage2_predictor.py:947`). Scaler, `theta0`, inner CV and baselines (b)/(c)/(d) are all computed from the remaining workloads (`:581-631`), and inner folds refit the scaler per fold (`:423`). A post-freeze guard asserts no overlap (`:975`).
- **`predict` / `evaluate`:** `predict` opens only the frozen JSON and the feature CSV (`:1048-1050`). `evaluate` verifies all 5 payload hashes first (`:1148-1150`), contains no fit calls, and `load_frozen` raises on a hash mismatch (`:566-569`).
- **Features:** all 5 frozen JSONs carry the same 13 `feature_names`, and each is in the PBS `FEAT_20_NAMES` (`scripts/sirius_stage2_phase_b_eval.pbs:325-335`).
- **Maths vs protocol §5:** each item below matches.
  - Standardization: ddof=0, σ<1e-8 → 0, test clip ±4, train unclipped (`:274-278`, `:298-299`, `:373`).
  - `theta0` (`:304`).
  - Linear ridge, 49 grid points (`:322-333`, `:390-391`).
  - RBF ridge with `H K H`, 36 grid points (`:310-319`, `:336-350`, `:392-394`).
  - `0.7*LOCTO + 0.3*LOWO` (`:78`, `:434`) and tie-break (`:438-450`).
  - Baselines (`:456-498`), Δ/y RMSE (`:734-758`), `C_32` regret (`:760-778`), split-rep regret (`:789-797`).
  - Bootstrap, 10,000 resamples, seed 20261224 (`:87`, `:663-690`).

## Q2. Frozen artifact integrity — PASS on content; file hashes unverified

- All 5 `frozen_stage2_*.json` files and the manifest exist.
- `train_wl_ids` are `S2_T*` only, so they are disjoint from `S2_V*` and `S2_R*`. Each LOCTO model omits exactly its excluded family's 12 IDs (36 workloads each; `full48` has 48), and `excluded_family` / `train_families` agree.
- The `payload_sha256` in each JSON matches `cv_model_selection_summary.json` (lines 4403, 6339, 8271, 10207, 12125) and `locto_phase_a_24designs_summary.md:14-18`.
- The current `workloads/stage2_synth_train_48.csv` is row-for-row identical to the Phase A snapshot in `results/stage2_phase_a_train/job_72789/`.

## Q3. PBS script and `evaluate` compatibility — PASS

- **Guards present:**
  - Frozen manifest check (`pbs:69-74`; pipefail propagates a failure).
  - ccbench SHA pin (`:14`, `:105-108`).
  - Single 96-core host: `select=4` and `place=group=host` (`:4-5`), unique-host check (`:59-66`), `Cpus_allowed_list` `0-95` (`:135-138`), `Mems_allowed_list` `0-3` (`:139-142`).
  - 32 builds with `-j 16` (`:239`), `TRACE=0` / `BACK_OFF=0` (`:229-230`), and an `nm` audit of 3 executables per combo (`:242-250`).
- **CSV names:** the 5 files written (`:556`, `:566-567`, `:577-578`) are the ones `evaluate` reads (`predictor:1165-1172`).
- **Columns:** `wl_id, variant, rep, log_tps, commits, extime, bomb_l1_commits` are all present (`pbs:433-442`). The feature CSV has no `variant` column, which the predictor tolerates.
- **Labels:** the real CSV has `benchmark` and no `family` column, so routing to `tpcc_silo.exe` / `bomb_silo.exe` is correct (`scripts/stage2_workload_cli.py:89`, `:130-176`). The label is written into `family` (`pbs:471`) and read back by the predictor (`:180`, `:212`, `:1067`).
- **B1 designs:** `none`, `AB` and the 8 held-out designs (`pbs:297`) match what `evaluate` requires (`predictor:1168`), so denominators are same-node, same-phase `none`.
- **Workload CSVs:** 48 / 16 / 12 rows, with 8 TPC-C and 4 BoMB. BoMB thread sums equal `threads` and `bomb_s5_th` is 0.
- **Run count:** 4,212 is asserted (`pbs:581-582`).

## Q4. Walltime and failure modes — PASS, with unmeasured margin

- **Non-finite `abort_rate`:** guarded (`pbs:387-388`).
- **0-commit candidates:** give `log_tps = 0` (`:406`).
- **BoMB L1 line:** `ccbench/common/result.cc:736-749` prints every transaction type unconditionally, so the regex (`pbs:392`) matches even at 0 commits. Only `none` raises on L1 == 0 (`:396-397`).
- **Feature finiteness:** all 20 features are finite by construction (`ccbench/cc/silo/include/silo_baseline_features.hh:293-359`), for TPC-C and BoMB as well.
- **Timeout:** a run over 240 s saves its partial log and aborts the job (`pbs:347-350`).
- **Resources:** `gen`, 4 VN, 10:00:00 is within queue limits; maximum cost is 40 VN·h.
- **Walltime estimate:** Phase A averaged 5.31 s/run (`progress.log:58`), so the 3,024 YCSB runs take about 268 min. That leaves roughly 15 s/run for the 1,188 B3 runs. There is no Sirius timing for TPC-C or BoMB loads; the only evidence is that every real row finished inside 60 s locally (`results/stage2_32combos_audit/final_head_audit_run.log:97-108`).

## Non-blocking notes

1. **Held-out designs at scale:** the 8 held-out designs have never run at Sirius scale. B1 runs them first, so a hang or epoch stall would abort within the first few minutes.
2. **Smoke evidence SHA:** the 76-row and 128-trace smoke ran at ccbench `2a0ed96`; only `ABCDE` was re-verified at `76432b8`. The local ccbench HEAD is `76432b8` and is the source I read.
3. **Freeze discipline:** the LOCTO-on-Phase-A numbers are already visible (pooled reduction −0.16%, `locto_phase_a_24designs_summary.md:105`). The freeze must not be regenerated or swapped to `best_linear_15` after seeing them.
4. **Warning only:** `evaluate` treats a Phase A data-hash mismatch as a warning, not an error (`predictor:1156-1163`).
5. **Clip on training workloads:** Axis 2 predictions clip training features that were unclipped at fit; this only matters if a training |z̃| exceeds 4.
6. **PBS log name:** `-o .../pbs_job.log` is a fixed name, so a resubmission overwrites it.
7. **Before `qsub`:** the frozen directory and the Phase B script are untracked and must be synced to Sirius. `rbudgetcheck` and your explicit approval are still required.

VERDICT: PASS
