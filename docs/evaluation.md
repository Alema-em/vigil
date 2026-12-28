# Vigil evaluation

Dataset: 200 accounts × 30 simulated days (seed 7). Held-out window: days 22+ (6322 transactions, 574 fraud, 5748 normal, 81 episodes).
Forest fit on days 1–14 normals; calibrated on days 15–21 normals; evaluated on days 22–30.
Medium threshold: risk >= 40 (ML-alone cut: anomaly >= 0.667).
Calibrated model ready: True.

## Transaction-level

| mode | precision | recall | F1 | FPR (normals) | TP | FP | FN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| rules | 0.841 | 0.552 | 0.667 | 0.010 | 317 | 60 | 257 |
| ml | 0.791 | 0.291 | 0.425 | 0.008 | 167 | 44 | 407 |
| combined | 0.787 | 0.678 | 0.728 | 0.018 | 389 | 105 | 185 |
| supervised | 0.988 | 0.890 | 0.937 | 0.001 | 511 | 6 | 63 |

## Episode-level recall

| mode | recall | caught | episodes |
| --- | ---: | ---: | ---: |
| rules | 0.938 | 76 | 81 |
| ml | 0.840 | 68 | 81 |
| combined | 1.000 | 81 | 81 |
| supervised | 1.000 | 81 | 81 |

## ML-only at fixed false-positive rates

| target FPR | precision | recall | F1 | actual FPR | threshold |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.5% | 0.840 | 0.275 | 0.415 | 0.005 | 0.7431 |
| 1.0% | 0.756 | 0.308 | 0.438 | 0.010 | 0.5875 |
| 2.0% | 0.660 | 0.395 | 0.495 | 0.020 | 0.4940 |

Average precision (ML-only): **0.627**.

Precision–recall curve: [`docs/pr_curve.png`](pr_curve.png).

## Episode recall by pattern (rules vs combined)

| pattern | rules | combined | episodes |
| --- | ---: | ---: | ---: |
| account_takeover | 1.000 | 1.000 | 11 |
| account_takeover_local | 0.909 | 1.000 | 11 |
| burst | 1.000 | 1.000 | 8 |
| card_testing | 1.000 | 1.000 | 13 |
| fraud_ring | 1.000 | 1.000 | 11 |
| impossible_travel | 1.000 | 1.000 | 10 |
| low_and_slow | 0.765 | 1.000 | 17 |

## Ring-episode recall

A ring episode is caught if any of its transactions is flagged. The second row drops the shared-device rule so the rule's contribution is visible.

| rules | recall | caught | episodes |
| --- | ---: | ---: | ---: |
| with shared_device | 1.000 | 11 | 11 |
| without shared_device | 0.000 | 0 | 11 |

## Notes

- IsolationForest is fit on days 1–14 normals and calibrated on days 15–21 normals (empirical CDF of −decision_function). The 99th percentile of validation normals maps to anomaly 0.5; the 99.9th maps to 0.9.
- Combined risk uses noisy-or: `risk = round(100 * (1 - (1 - max_rule) * (1 - 0.6 * anomaly)))`. ML alone can reach medium but not high.
- Supervised (HistGradientBoosting on the 6 features + 4 rule scores) is a labeled reference ceiling, not the production path. See docs/decisions.md.
- Episode split for the supervised model uses each episode's first timestamp so no fraud sequence straddles the train/eval boundary.
