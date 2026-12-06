# Vigil evaluation

Held-out window: days 22+ (6233 transactions, 485 fraud, 70 episodes).
Medium threshold: risk >= 40.
Model ready: True.

## Transaction-level

| mode | precision | recall | F1 | TP | FP | FN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| rules | 0.948 | 0.530 | 0.680 | 257 | 14 | 228 |
| ml | 0.221 | 0.897 | 0.354 | 435 | 1537 | 50 |
| combined | 0.948 | 0.530 | 0.680 | 257 | 14 | 228 |

## Episode-level recall

| mode | recall | caught | episodes |
| --- | ---: | ---: | ---: |
| rules | 0.914 | 64 | 70 |
| ml | 1.000 | 70 | 70 |
| combined | 0.914 | 64 | 70 |

## Episode recall by pattern (combined)

| pattern | rules | ml | combined | episodes |
| --- | ---: | ---: | ---: | ---: |
| account_takeover | 1.000 | 1.000 | 1.000 | 11 |
| account_takeover_local | 0.909 | 1.000 | 0.909 | 11 |
| burst | 1.000 | 1.000 | 1.000 | 8 |
| card_testing | 1.000 | 1.000 | 1.000 | 13 |
| impossible_travel | 1.000 | 1.000 | 1.000 | 10 |
| low_and_slow | 0.706 | 1.000 | 0.706 | 17 |

## Notes

- Rules fire at ingest; ML scores are recomputed offline from Postgres history with the trained IsolationForest so the held-out days are never used for training.
- `account_takeover_local` and `low_and_slow` are designed to be hard for geo/velocity; ML-only episode recall is higher on those patterns.
- With PLAN.md weights (0.6 rules / 0.4 ML), a pure ML signal maxes at risk 40, so at the medium threshold combined often matches rules-only unless a rule also fired. ML-only (anomaly×100 ≥ medium) shows the model's raw coverage/precision.
- Numbers are honest: the first IsolationForest trades a lot of precision for recall; Phase 5+ can tune features and thresholds.
