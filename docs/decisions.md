# Design decisions

## Unsupervised forest in production; supervised as a ceiling

Real card networks label fraud late and sparsely. An IsolationForest trained only on normals matches that constraint: it does not need fraud labels at train time, and calibration uses held-out normals rather than the fit window.

The supervised HistGradientBoostingClassifier (six ML features plus the three rule scores, episode-aware split on days 1–21 vs 22–30) is reported as “supervised (reference)” in evaluation. It shows how much headroom labels buy. It is not the live scoring path, and it never uses `episode_id` or `pattern` as features.

## Calibrated percentiles instead of a fixed sigmoid

Mapping `sigmoid(-5 * decision_function)` put a large share of normal traffic above 0.4, so the linear blend could never use ML as a medium alert on its own without drowning in false positives. Ranking raw scores against validation normals and anchoring p99 → 0.5 / p999 → 0.9 keeps typical traffic low while still letting extreme tails reach medium under noisy-or.

## Noisy-or instead of a linear blend

`risk = round(100 * (0.6 * max_rule + 0.4 * anomaly))` capped an ML-only signal at 40, so patterns the forest caught that rules missed never became alerts. Noisy-or with `ml_signal = 0.6 * anomaly` lets a strong ML signal alone hit medium, keeps ML alone below high, and raises risk when rules and ML agree.
