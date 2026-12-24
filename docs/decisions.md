# Design decisions

## Unsupervised forest in production; supervised as a ceiling

Real card networks label fraud late and sparsely. An IsolationForest trained only on normals matches that constraint: it does not need fraud labels at train time, and calibration uses held-out normals rather than the fit window.

The supervised HistGradientBoostingClassifier (six ML features plus the three rule scores, episode-aware split on days 1–21 vs 22–30) is reported as “supervised (reference)” in evaluation. It shows how much headroom labels buy. It is not the live scoring path, and it never uses `episode_id` or `pattern` as features.

## Calibrated percentiles instead of a fixed sigmoid

Mapping `sigmoid(-5 * decision_function)` put a large share of normal traffic above 0.4, so the linear blend could never use ML as a medium alert on its own without drowning in false positives. Ranking raw scores against validation normals and anchoring p99 → 0.5 / p999 → 0.9 keeps typical traffic low while still letting extreme tails reach medium under noisy-or.

## Noisy-or instead of a linear blend

`risk = round(100 * (0.6 * max_rule + 0.4 * anomaly))` capped an ML-only signal at 40, so patterns the forest caught that rules missed never became alerts. Noisy-or with `ml_signal = 0.6 * anomaly` lets a strong ML signal alone hit medium, keeps ML alone below high, and raises risk when rules and ML agree.

## Ingest throughput

Measured on an Intel Core Ultra 5 125H, 15.6 GB RAM, Windows 11, Docker Desktop with WSL2 (Docker reported 18 CPUs and about 7.6 GB RAM for the VM). The load test posts mixed simulator traffic (400 accounts, 40 days, seed 99, 5% fraud) for 15 seconds per target rate and stops when achieved throughput falls below 90% of the target or the error rate exceeds 1%.

The first run used the development compose file: uvicorn `--reload`, one worker. Later rows keep that process model until the bench override. Each code change was measured on its own.

| setup | change | target tx/s | achieved tx/s | p95 ms | kept up |
| --- | --- | ---: | ---: | ---: | --- |
| reload, 1 worker | none (baseline) | 50 | 17.51 | 15070 | no |
| reload, 1 worker | IsolationForest `n_jobs=1` at load | 50 | 20.72 | 13365 | no |
| reload, 1 worker | skip `session.refresh` after insert | 50 | 21.57 | 11349 | no |
| reload, 1 worker | one commit per payment | 50 | 24.01 | 11058 | no |
| reload, 1 worker | pool size 20, overflow 20 | 50 | 15.27 | 19894 | no |
| reload, 1 worker | register the feature Lua script once | 50 | 29.23 | 5812 | no |
| bench, 1 worker | no `--reload`, no access log | 50 | 40.25 | 3332 | no |
| bench, 4 workers | `UVICORN_WORKERS=4` | 50 | 49.85 | 150 | yes |
| bench, 4 workers | same | 100 | 35.84 | 14855 | no |

Raising the pool did not help on this machine; the 15.27 tx/s run looks like noise on a loaded laptop, and the later script-cache run recovered. One worker still tops out near 40 tx/s because each IsolationForest score takes about 16 ms on the event loop. Four workers keep up at 50 tx/s and fall behind at 100. Throughput on this hardware is modest.

`loadtest/results/latest.json` is the four-worker bench run.
