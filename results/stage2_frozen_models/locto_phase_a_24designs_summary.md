# Stage 2 model selection and LOCTO check on Phase A (24 training designs)

Each `frozen_stage2_locto_<family>.json` (selected, standardized and fitted without the
excluded family) is evaluated on its excluded family's 12 workloads x 24 Phase A designs
(46 within-training single-bit Delta edges per workload). Regret uses the C_24 candidate
set and C_24 oracle. CIs: paired workload block bootstrap, 10000 resamples, seed 20261224.
Split-rep regret: oracle design picked on repetition 1, all outcomes taken from the
remaining repetitions (may be negative). This is an execution-record based check.

## Frozen models

| model | N | selected_primary_15 | cv_score | rmse_locto | rmse_lowo | best_linear_15 | selected_sensitivity_18 | (b) | payload_sha256 |
|---|---|---|---|---|---|---|---|---|---|
| full48 | 48 | grouped_rbf_ridge(gamma=0.0384615, lam=10, s_main=1, s_pair=0.5) | 1.33384 | 1.37108 | 1.24695 | grouped_linear_ridge(lam_main=300, lam_pair=1000) | grouped_rbf_ridge(gamma=0.0384615, lam=10, s_main=1, s_pair=0.5) | CD | `7611306e92981b8eb287a441e92dd07a2384b0e245cdcb1ca2431b6e86784b5d` |
| locto_single_hot | 36 | grouped_linear_ridge(lam_main=1000, lam_pair=1000) | 1.35313 | 1.37891 | 1.29298 | grouped_linear_ridge(lam_main=1000, lam_pair=1000) | grouped_linear_ridge(lam_main=1000, lam_pair=1000) | CD | `8f958ec58e0b1c30ad1dd16451b020812494d29cac85101b27c6c6aaa4acb760` |
| locto_multi_hot | 36 | grouped_rbf_ridge(gamma=0.0769231, lam=3, s_main=1, s_pair=1) | 1.33574 | 1.44634 | 1.07765 | grouped_linear_ridge(lam_main=1000, lam_pair=1000) | grouped_rbf_ridge(gamma=0.0769231, lam=3, s_main=1, s_pair=1) | CD | `c7f4faa2c972b6c1e1f05e4c93d675eb9bf9e2b959c3038e45c20f6c64c0d67a` |
| locto_zipf_skew | 36 | grouped_rbf_ridge(gamma=0.153846, lam=30, s_main=1, s_pair=0.5) | 1.25713 | 1.30237 | 1.15159 | grouped_linear_ridge(lam_main=1000, lam_pair=1000) | grouped_rbf_ridge(gamma=0.153846, lam=30, s_main=1, s_pair=0.5) | CD | `9a20536c2d046c98790349a450eee2c007e04351e2db326681d512b03c4e4029` |
| locto_long_read_mixed | 36 | grouped_linear_ridge(lam_main=300, lam_pair=1000) | 1.48584 | 1.53472 | 1.37180 | grouped_linear_ridge(lam_main=300, lam_pair=1000) | grouped_linear_ridge(lam_main=300, lam_pair=1000) | CD | `b7f9237126019dd5b827fe90add10d07a2e84b6a40d5d9c58302b2db1ca6b3c2` |

Baseline (c) tree of `full48`:

```
if conflict_top1_share <= 0.465156:
    if first_conflict_rel_pos <= 0.275715:
        -> DE (n_train=17, train_sum_y=2.1166)
    else:
        -> none (n_train=12, train_sum_y=0.0000)
else:
    if reader_lock_wait_rate <= 0.0788324:
        -> CD (n_train=8, train_sum_y=1.4326)
    else:
        -> CDE (n_train=11, train_sum_y=10.1038)
```

Baseline (c) tree of `locto_single_hot`:

```
if conflict_top1_share <= 0.735283:
    if abort_share_lock_fail <= 0.708287:
        -> DE (n_train=22, train_sum_y=1.9558)
    else:
        -> CD (n_train=4, train_sum_y=0.7938)
else:
    if first_conflict_rel_pos <= 0.286544:
        -> CDE (n_train=6, train_sum_y=4.7127)
    else:
        -> CE (n_train=4, train_sum_y=4.0390)
```

Baseline (c) tree of `locto_multi_hot`:

```
if abort_share_lock_fail <= 0.501305:
    if abort_share_lock_fail <= 0.154235:
        -> DE (n_train=19, train_sum_y=1.6656)
    else:
        -> CD (n_train=4, train_sum_y=0.1380)
else:
    if conflict_readonly_share <= 0.000120225:
        -> CD (n_train=4, train_sum_y=1.2111)
    else:
        -> CDE (n_train=9, train_sum_y=5.9742)
```

Baseline (c) tree of `locto_zipf_skew`:

```
if reader_lock_wait_rate <= 0.07157:
    if conflict_top1_share <= 0.275281:
        -> DE (n_train=22, train_sum_y=1.6024)
    else:
        -> CD (n_train=5, train_sum_y=0.9564)
else:
    -> CDE (n_train=9, train_sum_y=6.0668)
```

Baseline (c) tree of `locto_long_read_mixed`:

```
if reader_lock_wait_rate <= 0.0425921:
    if abort_share_lock_fail <= 0.716236:
        -> D (n_train=16, train_sum_y=0.0556)
    else:
        -> CD (n_train=4, train_sum_y=0.6420)
else:
    if reader_lock_wait_rate <= 0.0788324:
        -> CD (n_train=4, train_sum_y=1.1685)
    else:
        -> CDE (n_train=12, train_sum_y=10.2218)
```

## Pooled LOCTO, 4 excluded families (n = 48 workloads)

**Delta-RMSE, edge set `within_train_46`** (46 edges/workload, 2208 total; sign accuracy on |Delta_actual| >= 0.05: n = 1274)

| method | Delta-RMSE | sign accuracy |
|---|---|---|
| (a) always none | 1.5603 | n/a |
| (d) design-only [15] | 1.4247 | 0.763 |
| model = selected_primary_15 | 1.4271 | 0.765 |
| best_linear_15 | 1.3783 | 0.768 |
| (d) design-only [18] | 1.4298 | 0.779 |
| selected_sensitivity_18 | 1.4309 | 0.773 |

- Delta-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction -0.16% (95% CI [-8.83, 6.38]), RMSE diff 0.0023 (95% CI [-0.0935, 0.1166])
- Delta-RMSE: best_linear_15 vs (d) design-only [15]: reduction 3.26% (95% CI [-1.68, 7.08]), RMSE diff -0.0464 (95% CI [-0.1046, 0.0221])
- Delta-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction -0.08% (95% CI [-8.88, 6.59]), RMSE diff 0.0012 (95% CI [-0.0974, 0.1182])

| mod | n | (d) [15] | model | reduction % | 95% CI (reduction %) | 95% CI (RMSE diff) |
|---|---|---|---|---|---|---|
| A | 432 | 2.4351 | 2.4409 | -0.24 | [-10.39, 7.65] | [-0.1887, 0.2331] |
| B | 480 | 1.2161 | 1.2826 | -5.46 | [-20.82, 5.19] | [-0.0641, 0.2189] |
| C | 432 | 1.4854 | 1.4123 | 4.92 | [0.31, 9.19] | [-0.1438, -0.0041] |
| D | 432 | 0.1785 | 0.2031 | -13.82 | [-28.57, -6.59] | [0.0127, 0.0392] |
| E | 432 | 0.7508 | 0.7663 | -2.07 | [-5.98, 0.25] | [-0.0019, 0.0364] |

| method (collapse y < -4.605: n = 158; non-collapse: n = 2050) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | 5.3134 | 0.6679 |
| (d) design-only [15] | 4.2613 | 0.8870 |
| model = selected_primary_15 | 4.0354 | 0.9687 |
| best_linear_15 | 4.0165 | 0.8961 |
| (d) design-only [18] | 4.2635 | 0.8949 |
| selected_sensitivity_18 | 4.0315 | 0.9761 |

**y-RMSE, design set `train_23`** (23 non-none designs/workload, 1104 cells)

| method | y-RMSE |
|---|---|
| (a) always none | 1.9642 |
| (d) design-only [15] | 1.7171 |
| model = selected_primary_15 | 1.7124 |
| best_linear_15 | 1.6321 |
| (d) design-only [18] | 1.7189 |
| selected_sensitivity_18 | 1.7147 |

- y-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction 0.27% (95% CI [-11.72, 9.46]), RMSE diff -0.0047 (95% CI [-0.1667, 0.1886])
- y-RMSE: best_linear_15 vs (d) design-only [15]: reduction 4.95% (95% CI [-2.13, 10.36]), RMSE diff -0.0850 (95% CI [-0.1858, 0.0337])
- y-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction 0.25% (95% CI [-11.89, 9.57]), RMSE diff -0.0042 (95% CI [-0.1685, 0.1914])

| method (collapse y < -4.605: n = 64; non-collapse: n = 1040) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | 7.4997 | 0.7964 |
| (d) design-only [15] | 5.6136 | 1.0912 |
| model = selected_primary_15 | 5.1438 | 1.2185 |
| best_linear_15 | 5.0805 | 1.1132 |
| (d) design-only [18] | 5.6159 | 1.0935 |
| selected_sensitivity_18 | 5.1424 | 1.2222 |

**Selection, set `c24`** (24 candidates for predictive methods; oracle over 24 designs)

| method | Mean Regret % | Max Regret % | within 2% rate | Spearman rho | split-rep Mean Regret % |
|---|---|---|---|---|---|
| (a) always none | 20.669 | 81.378 | 0.333 | n/a | 19.910 |
| (b) best fixed design | 10.592 | 51.280 | 0.375 | n/a | 9.643 |
| (c) shallow tree | 6.097 | 35.440 | 0.542 | n/a | 5.243 |
| (d) design-only [15] | 17.941 | 79.058 | 0.271 | 0.587 | 17.226 |
| model = selected_primary_15 | 10.996 | 73.926 | 0.500 | 0.629 | 9.963 |
| best_linear_15 | 10.403 | 52.631 | 0.438 | 0.614 | 9.519 |
| (d) design-only [18] | 11.079 | 61.065 | 0.375 | 0.590 | 10.216 |
| selected_sensitivity_18 | 11.752 | 73.926 | 0.458 | 0.634 | 10.764 |

- Mean Regret diff `model_minus_a`: -9.673 pt (95% CI [-17.669, -2.279])
- Mean Regret diff `model_minus_b`: 0.404 pt (95% CI [-3.481, 4.969])
- Mean Regret diff `model_minus_c`: 4.899 pt (95% CI [0.431, 9.970])
- Mean Regret diff `model_minus_d`: -6.945 pt (95% CI [-13.644, -1.037])
- Mean Regret diff `model18_minus_d18`: 0.673 pt (95% CI [-3.380, 5.269])

## Excluded family `single_hot` (n = 12 workloads)

**Delta-RMSE, edge set `within_train_46`** (46 edges/workload, 552 total; sign accuracy on |Delta_actual| >= 0.05: n = 243)

| method | Delta-RMSE | sign accuracy |
|---|---|---|
| (a) always none | 0.3647 | n/a |
| (d) design-only [15] | 1.2134 | 0.638 |
| model = selected_primary_15 | 1.2825 | 0.650 |
| best_linear_15 | 1.2825 | 0.650 |
| (d) design-only [18] | 1.2184 | 0.654 |
| selected_sensitivity_18 | 1.2907 | 0.671 |

- Delta-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction -5.70% (95% CI [-18.73, 11.48]), RMSE diff 0.0691 (95% CI [-0.1297, 0.2434])
- Delta-RMSE: best_linear_15 vs (d) design-only [15]: reduction -5.70% (95% CI [-18.73, 11.48]), RMSE diff 0.0691 (95% CI [-0.1297, 0.2434])
- Delta-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction -5.94% (95% CI [-19.13, 11.47]), RMSE diff 0.0723 (95% CI [-0.1300, 0.2502])

| mod | n | (d) [15] | model | reduction % | 95% CI (reduction %) | 95% CI (RMSE diff) |
|---|---|---|---|---|---|---|
| A | 108 | 2.2833 | 2.4142 | -5.74 | [-19.08, 12.86] | [-0.2708, 0.4786] |
| B | 120 | 0.8373 | 0.9060 | -8.21 | [-29.31, 21.30] | [-0.1694, 0.2596] |
| C | 108 | 1.1487 | 1.1968 | -4.19 | [-14.85, 7.17] | [-0.0820, 0.1706] |
| D | 108 | 0.0891 | 0.1353 | -51.81 | [-95.89, -29.45] | [0.0290, 0.0659] |
| E | 108 | 0.4528 | 0.4641 | -2.50 | [-20.31, 10.53] | [-0.0525, 0.0864] |

| method (collapse y < -4.605: n = 0; non-collapse: n = 552) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | n/a | 0.3647 |
| (d) design-only [15] | n/a | 1.2134 |
| model = selected_primary_15 | n/a | 1.2825 |
| best_linear_15 | n/a | 1.2825 |
| (d) design-only [18] | n/a | 1.2184 |
| selected_sensitivity_18 | n/a | 1.2907 |

**y-RMSE, design set `train_23`** (23 non-none designs/workload, 276 cells)

| method | y-RMSE |
|---|---|
| (a) always none | 0.3975 |
| (d) design-only [15] | 1.5213 |
| model = selected_primary_15 | 1.5981 |
| best_linear_15 | 1.5981 |
| (d) design-only [18] | 1.5215 |
| selected_sensitivity_18 | 1.6013 |

- y-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction -5.05% (95% CI [-22.21, 16.38]), RMSE diff 0.0768 (95% CI [-0.2405, 0.3573])
- y-RMSE: best_linear_15 vs (d) design-only [15]: reduction -5.05% (95% CI [-22.21, 16.38]), RMSE diff 0.0768 (95% CI [-0.2405, 0.3573])
- y-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction -5.24% (95% CI [-22.58, 16.38]), RMSE diff 0.0798 (95% CI [-0.2404, 0.3630])

| method (collapse y < -4.605: n = 0; non-collapse: n = 276) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | n/a | 0.3975 |
| (d) design-only [15] | n/a | 1.5213 |
| model = selected_primary_15 | n/a | 1.5981 |
| best_linear_15 | n/a | 1.5981 |
| (d) design-only [18] | n/a | 1.5215 |
| selected_sensitivity_18 | n/a | 1.6013 |

**Selection, set `c24`** (24 candidates for predictive methods; oracle over 24 designs)

| method | Mean Regret % | Max Regret % | within 2% rate | Spearman rho | split-rep Mean Regret % |
|---|---|---|---|---|---|
| (a) always none | 14.514 | 64.792 | 0.417 | n/a | 14.791 |
| (b) best fixed design | 6.073 | 28.227 | 0.417 | n/a | 6.003 |
| (c) shallow tree | 5.295 | 20.528 | 0.500 | n/a | 5.299 |
| (d) design-only [15] | 6.073 | 28.227 | 0.417 | 0.409 | 6.003 |
| model = selected_primary_15 | 5.272 | 34.305 | 0.583 | 0.408 | 5.129 |
| best_linear_15 | 5.272 | 34.305 | 0.583 | 0.408 | 5.129 |
| (d) design-only [18] | 6.073 | 28.227 | 0.417 | 0.400 | 6.003 |
| selected_sensitivity_18 | 6.418 | 34.305 | 0.583 | 0.428 | 6.256 |

- Mean Regret diff `model_minus_a`: -9.242 pt (95% CI [-21.496, 2.892])
- Mean Regret diff `model_minus_b`: -0.801 pt (95% CI [-6.937, 6.484])
- Mean Regret diff `model_minus_c`: -0.023 pt (95% CI [-3.610, 3.607])
- Mean Regret diff `model_minus_d`: -0.801 pt (95% CI [-6.937, 6.484])
- Mean Regret diff `model18_minus_d18`: 0.345 pt (95% CI [-5.401, 7.436])

## Excluded family `multi_hot` (n = 12 workloads)

**Delta-RMSE, edge set `within_train_46`** (46 edges/workload, 552 total; sign accuracy on |Delta_actual| >= 0.05: n = 342)

| method | Delta-RMSE | sign accuracy |
|---|---|---|
| (a) always none | 1.9259 | n/a |
| (d) design-only [15] | 1.5965 | 0.836 |
| model = selected_primary_15 | 1.6373 | 0.804 |
| best_linear_15 | 1.5206 | 0.836 |
| (d) design-only [18] | 1.6017 | 0.836 |
| selected_sensitivity_18 | 1.6385 | 0.798 |

- Delta-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction -2.56% (95% CI [-39.39, 13.61]), RMSE diff 0.0408 (95% CI [-0.2465, 0.4363])
- Delta-RMSE: best_linear_15 vs (d) design-only [15]: reduction 4.75% (95% CI [-7.42, 8.91]), RMSE diff -0.0758 (95% CI [-0.1743, 0.0770])
- Delta-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction -2.30% (95% CI [-39.70, 14.24]), RMSE diff 0.0368 (95% CI [-0.2594, 0.4411])

| mod | n | (d) [15] | model | reduction % | 95% CI (reduction %) | 95% CI (RMSE diff) |
|---|---|---|---|---|---|---|
| A | 108 | 2.6841 | 2.7468 | -2.33 | [-45.76, 17.04] | [-0.5218, 0.8423] |
| B | 120 | 1.5079 | 1.7325 | -14.90 | [-96.91, 8.17] | [-0.1435, 0.7125] |
| C | 108 | 1.7274 | 1.5717 | 9.01 | [-5.57, 17.43] | [-0.3295, 0.0670] |
| D | 108 | 0.1510 | 0.1864 | -23.41 | [-96.74, 3.34] | [-0.0066, 0.0901] |
| E | 108 | 0.5374 | 0.5628 | -4.72 | [-19.05, 12.40] | [-0.0528, 0.0885] |

| method (collapse y < -4.605: n = 57; non-collapse: n = 495) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | 5.6275 | 0.6995 |
| (d) design-only [15] | 4.4813 | 0.7278 |
| model = selected_primary_15 | 4.0009 | 1.0706 |
| best_linear_15 | 4.1261 | 0.7862 |
| (d) design-only [18] | 4.4800 | 0.7414 |
| selected_sensitivity_18 | 3.9850 | 1.0795 |

**y-RMSE, design set `train_23`** (23 non-none designs/workload, 276 cells)

| method | y-RMSE |
|---|---|
| (a) always none | 2.3532 |
| (d) design-only [15] | 1.8424 |
| model = selected_primary_15 | 1.9029 |
| best_linear_15 | 1.7129 |
| (d) design-only [18] | 1.8447 |
| selected_sensitivity_18 | 1.9052 |

- y-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction -3.28% (95% CI [-55.99, 21.81]), RMSE diff 0.0604 (95% CI [-0.4611, 0.7144])
- y-RMSE: best_linear_15 vs (d) design-only [15]: reduction 7.03% (95% CI [-12.93, 14.41]), RMSE diff -0.1295 (95% CI [-0.3153, 0.1590])
- y-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction -3.28% (95% CI [-56.47, 22.17]), RMSE diff 0.0605 (95% CI [-0.4699, 0.7209])

| method (collapse y < -4.605: n = 24; non-collapse: n = 252) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | 7.5465 | 0.8008 |
| (d) design-only [15] | 5.5580 | 0.8808 |
| model = selected_primary_15 | 4.5339 | 1.4171 |
| best_linear_15 | 4.7949 | 1.0119 |
| (d) design-only [18] | 5.5566 | 0.8869 |
| selected_sensitivity_18 | 4.5217 | 1.4242 |

**Selection, set `c24`** (24 candidates for predictive methods; oracle over 24 designs)

| method | Mean Regret % | Max Regret % | within 2% rate | Spearman rho | split-rep Mean Regret % |
|---|---|---|---|---|---|
| (a) always none | 26.577 | 81.378 | 0.333 | n/a | 25.759 |
| (b) best fixed design | 8.910 | 23.993 | 0.417 | n/a | 7.909 |
| (c) shallow tree | 10.347 | 23.993 | 0.250 | n/a | 9.011 |
| (d) design-only [15] | 18.191 | 62.761 | 0.250 | 0.708 | 17.654 |
| model = selected_primary_15 | 11.881 | 73.926 | 0.417 | 0.745 | 11.129 |
| best_linear_15 | 7.953 | 21.375 | 0.333 | 0.723 | 6.899 |
| (d) design-only [18] | 8.910 | 23.993 | 0.417 | 0.704 | 7.909 |
| selected_sensitivity_18 | 13.845 | 73.926 | 0.333 | 0.755 | 13.086 |

- Mean Regret diff `model_minus_a`: -14.696 pt (95% CI [-29.875, -1.561])
- Mean Regret diff `model_minus_b`: 2.971 pt (95% CI [-9.016, 18.400])
- Mean Regret diff `model_minus_c`: 1.534 pt (95% CI [-8.461, 16.070])
- Mean Regret diff `model_minus_d`: -6.310 pt (95% CI [-21.987, 7.125])
- Mean Regret diff `model18_minus_d18`: 4.935 pt (95% CI [-6.314, 19.564])

## Excluded family `zipf_skew` (n = 12 workloads)

**Delta-RMSE, edge set `within_train_46`** (46 edges/workload, 552 total; sign accuracy on |Delta_actual| >= 0.05: n = 347)

| method | Delta-RMSE | sign accuracy |
|---|---|---|
| (a) always none | 2.1492 | n/a |
| (d) design-only [15] | 1.7677 | 0.862 |
| model = selected_primary_15 | 1.7276 | 0.902 |
| best_linear_15 | 1.6752 | 0.885 |
| (d) design-only [18] | 1.7675 | 0.879 |
| selected_sensitivity_18 | 1.7270 | 0.908 |

- Delta-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction 2.26% (95% CI [0.43, 4.77]), RMSE diff -0.0400 (95% CI [-0.0751, -0.0076])
- Delta-RMSE: best_linear_15 vs (d) design-only [15]: reduction 5.23% (95% CI [1.57, 8.47]), RMSE diff -0.0924 (95% CI [-0.1489, -0.0247])
- Delta-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction 2.29% (95% CI [0.49, 4.77]), RMSE diff -0.0405 (95% CI [-0.0749, -0.0087])

| mod | n | (d) [15] | model | reduction % | 95% CI (reduction %) | 95% CI (RMSE diff) |
|---|---|---|---|---|---|---|
| A | 108 | 3.0107 | 2.9295 | 2.70 | [0.48, 5.74] | [-0.1518, -0.0138] |
| B | 120 | 1.4037 | 1.3705 | 2.37 | [0.58, 9.56] | [-0.0800, -0.0091] |
| C | 108 | 1.7588 | 1.7202 | 2.20 | [-0.13, 4.67] | [-0.0874, 0.0021] |
| D | 108 | 0.1826 | 0.1843 | -0.91 | [-2.47, 3.72] | [-0.0044, 0.0057] |
| E | 108 | 1.2610 | 1.2622 | -0.10 | [-0.54, 0.91] | [-0.0081, 0.0085] |

| method (collapse y < -4.605: n = 85; non-collapse: n = 467) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | 5.0766 | 0.8770 |
| (d) design-only [15] | 4.1574 | 0.7399 |
| model = selected_primary_15 | 4.0882 | 0.6970 |
| best_linear_15 | 3.9683 | 0.6715 |
| (d) design-only [18] | 4.1547 | 0.7423 |
| selected_sensitivity_18 | 4.0851 | 0.6986 |

**y-RMSE, design set `train_23`** (23 non-none designs/workload, 276 cells)

| method | y-RMSE |
|---|---|
| (a) always none | 2.7390 |
| (d) design-only [15] | 2.1647 |
| model = selected_primary_15 | 2.0950 |
| best_linear_15 | 2.0002 |
| (d) design-only [18] | 2.1651 |
| selected_sensitivity_18 | 2.0949 |

- y-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction 3.22% (95% CI [0.78, 6.33]), RMSE diff -0.0697 (95% CI [-0.1221, -0.0159])
- y-RMSE: best_linear_15 vs (d) design-only [15]: reduction 7.60% (95% CI [1.47, 12.11]), RMSE diff -0.1645 (95% CI [-0.2743, -0.0255])
- y-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction 3.24% (95% CI [0.80, 6.37]), RMSE diff -0.0702 (95% CI [-0.1225, -0.0164])

| method (collapse y < -4.605: n = 33; non-collapse: n = 243) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | 7.4167 | 1.0252 |
| (d) design-only [15] | 5.7677 | 0.8970 |
| model = selected_primary_15 | 5.5990 | 0.8531 |
| best_linear_15 | 5.3219 | 0.8353 |
| (d) design-only [18] | 5.7671 | 0.8985 |
| selected_sensitivity_18 | 5.5981 | 0.8536 |

**Selection, set `c24`** (24 candidates for predictive methods; oracle over 24 designs)

| method | Mean Regret % | Max Regret % | within 2% rate | Spearman rho | split-rep Mean Regret % |
|---|---|---|---|---|---|
| (a) always none | 27.616 | 77.827 | 0.250 | n/a | 26.579 |
| (b) best fixed design | 5.110 | 18.044 | 0.583 | n/a | 3.871 |
| (c) shallow tree | 3.526 | 18.044 | 0.750 | n/a | 2.752 |
| (d) design-only [15] | 23.278 | 79.058 | 0.333 | 0.716 | 22.167 |
| model = selected_primary_15 | 1.979 | 13.674 | 0.833 | 0.761 | 0.130 |
| best_linear_15 | 3.533 | 14.814 | 0.667 | 0.724 | 2.582 |
| (d) design-only [18] | 5.110 | 18.044 | 0.583 | 0.733 | 3.871 |
| selected_sensitivity_18 | 1.389 | 11.731 | 0.917 | 0.760 | -0.194 |

- Mean Regret diff `model_minus_a`: -25.638 pt (95% CI [-42.735, -9.433])
- Mean Regret diff `model_minus_b`: -3.131 pt (95% CI [-7.437, 1.404])
- Mean Regret diff `model_minus_c`: -1.548 pt (95% CI [-5.861, 2.505])
- Mean Regret diff `model_minus_d`: -21.300 pt (95% CI [-37.224, -7.095])
- Mean Regret diff `model18_minus_d18`: -3.721 pt (95% CI [-7.630, 0.272])

## Excluded family `long_read_mixed` (n = 12 workloads)

**Delta-RMSE, edge set `within_train_46`** (46 edges/workload, 552 total; sign accuracy on |Delta_actual| >= 0.05: n = 342)

| method | Delta-RMSE | sign accuracy |
|---|---|---|
| (a) always none | 1.1298 | n/a |
| (d) design-only [15] | 0.9869 | 0.678 |
| model = selected_primary_15 | 0.9142 | 0.667 |
| best_linear_15 | 0.9142 | 0.667 |
| (d) design-only [18] | 1.0014 | 0.711 |
| selected_sensitivity_18 | 0.9257 | 0.684 |

- Delta-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction 7.36% (95% CI [1.73, 16.62]), RMSE diff -0.0726 (95% CI [-0.1423, -0.0158])
- Delta-RMSE: best_linear_15 vs (d) design-only [15]: reduction 7.36% (95% CI [1.73, 16.62]), RMSE diff -0.0726 (95% CI [-0.1423, -0.0158])
- Delta-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction 7.55% (95% CI [2.08, 16.48]), RMSE diff -0.0756 (95% CI [-0.1437, -0.0193])

| mod | n | (d) [15] | model | reduction % | 95% CI (reduction %) | 95% CI (RMSE diff) |
|---|---|---|---|---|---|---|
| A | 108 | 1.4955 | 1.3699 | 8.40 | [-0.45, 17.50] | [-0.2489, 0.0055] |
| B | 120 | 0.9853 | 0.9376 | 4.85 | [-0.75, 24.89] | [-0.1638, 0.0086] |
| C | 108 | 1.1952 | 1.0569 | 11.57 | [6.73, 21.46] | [-0.2134, -0.0854] |
| D | 108 | 0.2516 | 0.2793 | -11.03 | [-31.27, -5.36] | [0.0140, 0.0468] |
| E | 108 | 0.4131 | 0.4730 | -14.51 | [-21.59, -5.42] | [0.0200, 0.0948] |

| method (collapse y < -4.605: n = 16; non-collapse: n = 536) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | 5.3907 | 0.6686 |
| (d) design-only [15] | 3.9944 | 0.7258 |
| model = selected_primary_15 | 3.8722 | 0.6428 |
| best_linear_15 | 3.8722 | 0.6428 |
| (d) design-only [18] | 4.0367 | 0.7391 |
| selected_sensitivity_18 | 3.9072 | 0.6534 |

**y-RMSE, design set `train_23`** (23 non-none designs/workload, 276 cells)

| method | y-RMSE |
|---|---|
| (a) always none | 1.4948 |
| (d) design-only [15] | 1.1828 |
| model = selected_primary_15 | 1.0797 |
| best_linear_15 | 1.0797 |
| (d) design-only [18] | 1.1889 |
| selected_sensitivity_18 | 1.0856 |

- y-RMSE: model = selected_primary_15 vs (d) design-only [15]: reduction 8.71% (95% CI [0.11, 21.42]), RMSE diff -0.1031 (95% CI [-0.2273, -0.0013])
- y-RMSE: best_linear_15 vs (d) design-only [15]: reduction 8.71% (95% CI [0.11, 21.42]), RMSE diff -0.1031 (95% CI [-0.2273, -0.0013])
- y-RMSE: selected_sensitivity_18 vs (d) design-only [18]: reduction 8.69% (95% CI [0.24, 21.17]), RMSE diff -0.1034 (95% CI [-0.2265, -0.0026])

| method (collapse y < -4.605: n = 7; non-collapse: n = 269) | RMSE collapse | RMSE non-collapse |
|---|---|---|
| (a) always none | 7.7245 | 0.8601 |
| (d) design-only [15] | 5.0367 | 0.8805 |
| model = selected_primary_15 | 4.8619 | 0.7622 |
| best_linear_15 | 4.8619 | 0.7622 |
| (d) design-only [18] | 5.0692 | 0.8841 |
| selected_sensitivity_18 | 4.8928 | 0.7656 |

**Selection, set `c24`** (24 candidates for predictive methods; oracle over 24 designs)

| method | Mean Regret % | Max Regret % | within 2% rate | Spearman rho | split-rep Mean Regret % |
|---|---|---|---|---|---|
| (a) always none | 13.967 | 47.950 | 0.333 | n/a | 12.513 |
| (b) best fixed design | 22.274 | 51.280 | 0.083 | n/a | 20.789 |
| (c) shallow tree | 5.220 | 35.440 | 0.667 | n/a | 3.911 |
| (d) design-only [15] | 24.223 | 61.065 | 0.083 | 0.513 | 23.079 |
| model = selected_primary_15 | 24.851 | 52.631 | 0.167 | 0.602 | 23.464 |
| best_linear_15 | 24.851 | 52.631 | 0.167 | 0.602 | 23.464 |
| (d) design-only [18] | 24.223 | 61.065 | 0.083 | 0.525 | 23.079 |
| selected_sensitivity_18 | 25.357 | 52.631 | 0.000 | 0.594 | 23.907 |

- Mean Regret diff `model_minus_a`: 10.884 pt (95% CI [2.867, 20.198])
- Mean Regret diff `model_minus_b`: 2.577 pt (95% CI [-2.227, 7.264])
- Mean Regret diff `model_minus_c`: 19.631 pt (95% CI [11.351, 28.560])
- Mean Regret diff `model_minus_d`: 0.629 pt (95% CI [-5.048, 6.174])
- Mean Regret diff `model18_minus_d18`: 1.134 pt (95% CI [-6.817, 7.357])
