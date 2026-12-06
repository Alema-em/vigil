# Vigil evaluation

Dataset: 200 accounts × 30 simulated days (seed 7). Held-out window: days 22+ (6233 transactions, 485 fraud, 5748 normal, 70 episodes).
Forest fit on days 1–14 normals; calibrated on days 15–21 normals; evaluated on days 22–30.
Medium threshold: risk >= 40 (ML-alone cut: anomaly >= 0.667).
Calibrated model ready: True.

## Transaction-level

| mode | precision | recall | F1 | FPR (normals) | TP | FP | FN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| rules | 0.948 | 0.530 | 0.680 | 0.002 | 257 | 14 | 228 |
| ml | 0.739 | 0.169 | 0.275 | 0.005 | 82 | 29 | 403 |
| combined | 0.867 | 0.594 | 0.705 | 0.008 | 288 | 44 | 197 |
| supervised | 0.993 | 0.920 | 0.955 | 0.001 | 446 | 3 | 39 |

## Episode-level recall

| mode | recall | caught | episodes |
| --- | ---: | ---: | ---: |
| rules | 0.914 | 64 | 70 |
| ml | 0.714 | 50 | 70 |
| combined | 1.000 | 70 | 70 |
| supervised | 1.000 | 70 | 70 |

## ML-only at fixed false-positive rates

| target FPR | precision | recall | F1 | actual FPR | threshold |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.5% | 0.738 | 0.163 | 0.267 | 0.005 | 0.7614 |
| 1.0% | 0.659 | 0.227 | 0.337 | 0.010 | 0.4992 |
| 2.0% | 0.548 | 0.285 | 0.374 | 0.020 | 0.4941 |

Average precision (ML-only): **0.490**.

Precision–recall curve: [`docs/pr_curve.png`](pr_curve.png).

## Episode recall by pattern (rules vs combined)

| pattern | rules | combined | episodes |
| --- | ---: | ---: | ---: |
| account_takeover | 1.000 | 1.000 | 11 |
| account_takeover_local | 0.909 | 1.000 | 11 |
| burst | 1.000 | 1.000 | 8 |
| card_testing | 1.000 | 1.000 | 13 |
| impossible_travel | 1.000 | 1.000 | 10 |
| low_and_slow | 0.706 | 1.000 | 17 |

## Notes

- IsolationForest is fit on days 1–14 normals and calibrated on days 15–21 normals (empirical CDF of −decision_function). The 99th percentile of validation normals maps to anomaly 0.5; the 99.9th maps to 0.9.
- Combined risk uses noisy-or: `risk = round(100 * (1 - (1 - max_rule) * (1 - 0.6 * anomaly)))`. ML alone can reach medium but not high.
- Supervised (HistGradientBoosting on the 6 features + 3 rule scores) is a labeled reference ceiling, not the production path. See docs/decisions.md.
- Episode split for the supervised model uses each episode's first timestamp so no fraud sequence straddles the train/eval boundary.
