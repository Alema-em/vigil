# Design decisions

## Unsupervised forest in production; supervised as a ceiling

Real card networks label fraud late and sparsely. An IsolationForest trained only on normals matches that constraint: it does not need fraud labels at train time, and calibration uses held-out normals rather than the fit window.

The supervised HistGradientBoostingClassifier (six ML features plus the four rule scores, episode-aware split on days 1–21 vs 22–30) is reported as “supervised (reference)” in evaluation. It shows how much headroom labels buy. It is not the live scoring path, and it never uses `episode_id` or `pattern` as features.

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

Raising the pool did not help on this machine; the 15.27 tx/s run looks like noise on a loaded laptop, and the later script-cache run recovered. At this point one worker topped out near 40 tx/s because each IsolationForest score ran for about 10 ms on the event loop (about 16 ms when measured from the host), and four workers kept up at 50 tx/s but fell behind at 100. The sections below show that cause being measured and removed.

After the timing run below, the scorer and the Redis overlap were measured on the same bench override.

| setup | change | target tx/s | achieved tx/s | p95 ms | kept up |
| --- | --- | ---: | ---: | ---: | --- |
| bench, 1 worker | FastIsolationScorer | 50 | 49.88 | 125 | yes |
| bench, 1 worker | FastIsolationScorer | 100 | 62.26 | 3446 | no |
| bench, 1 worker | rules and features overlapped | 50 | 49.69 | 1001 | yes |
| bench, 1 worker | rules and features overlapped | 100 | 66.56 | 7965 | no |

A later 1-worker sweep kept up at 100 (91.93 tx/s). The three-run medians below are the numbers to use; single sweeps on this laptop move around.

Two other changes were tried and reverted. Inserting the three rule-result rows with one Core `INSERT` raised the unqueued commit p50 from 3.24 ms to 5.08 ms, because the insert became an extra round trip before commit. Turning off `pool_pre_ping` did not lower stage times.

Final bench runs, median of three, remeasured with the shared-device rule on. The load test stops at the first step that does not keep up, so 400 and 800 tx/s were not reached. Mixed traffic is still 400 accounts, 40 days, seed 99, 5% fraud; the simulator now emits 60256 payments because rings are included.

| setup | target tx/s | achieved tx/s | p95 ms | kept up |
| --- | ---: | ---: | ---: | --- |
| bench, 1 worker | 50 | 49.88 | 76.74 | yes |
| bench, 1 worker | 100 | 99.68 | 119.84 | yes |
| bench, 1 worker | 200 | 36.79 | 13796.84 | no |
| bench, 4 workers | 50 | 49.93 | 74.63 | yes |
| bench, 4 workers | 100 | 99.73 | 85.37 | yes |
| bench, 4 workers | 200 | 89.12 | 12566.24 | no |

The one-worker 200 tx/s row is the median of the two runs that reached that step. The first one-worker run missed 100 tx/s (achieved 66.09, p95 7530.09 ms) and stopped there; the next two kept up at 100.

Headline row: bench override, 4 workers, target 100 tx/s, median of three runs, achieved 99.73 tx/s, p95 85.37 ms, kept up. One worker's median at 100 tx/s is 99.68 tx/s, p95 119.84 ms. At 200 tx/s both setups fall behind. The load generator is not the limit: at 200 tx/s with 4 workers, p95 is about 12.6 s, so requests are waiting on the API. What remains is DB commit (about 3.1 ms unqueued), Docker Desktop on WSL2, and this laptop CPU.

`loadtest/results/latest.json` is the third four-worker run (achieved 99.73 tx/s at target 100).

## Per-stage ingest timing (before the fast scorer)

`VIGIL_TIMING=1` records `time.perf_counter` around validate, DB flush, rules, features, ML score, DB commit, and publish. Bench override, one worker, same hardware as above.

The 50 tx/s load test from the Windows host did not keep up (achieved 30.54 tx/s, p50 2939 ms, p95 4774 ms, 0 errors). Timing itself adds overhead, and Docker Desktop's published port adds delay on the host. Under that queue the p50 milliseconds were:

| stage | p50 ms |
| --- | ---: |
| validate | 1182.81 |
| db_flush | 466.23 |
| rules | 280.63 |
| features | 105.80 |
| ml_score | 17.85 |
| db_commit | 259.08 |
| publish | 85.08 |

Those numbers mix waiting with work. Forty sequential POSTs from inside the backend container, with no queue, give the stage cost:

| stage | p50 ms |
| --- | ---: |
| validate | 1.69 |
| db_flush | 1.88 |
| rules | 0.69 |
| features | 0.35 |
| ml_score | 10.34 |
| db_commit | 4.10 |
| publish | 0.48 |

ML score is the largest stage on the unqueued path (10.34 ms). The next costs are DB commit (4.10 ms) and DB flush (1.88 ms). The earlier 16 ms figure was a host-side sklearn call; inside the container the same sklearn path is about 10 ms.

## Fast IsolationForest scorer

`FastIsolationScorer` flattens the 200 trees at model load and walks them in lockstep with numpy. It follows sklearn 1.9 and 1.10 `IsolationForest.decision_function`: float32 input, left child when `x[feature] <= threshold`, path length `depth + _average_path_length(n_node_samples) - 1`, then `score_samples = -2 ** (-mean_depth / c(max_samples))`, then subtract `offset_`. The fast path is used for sklearn 1.9 and 1.10. Any other version, or an estimator that is not a fitted IsolationForest, logs one warning and falls back to sklearn.

On the trained artifact inside the container, sklearn `decision_function` took 8.88 ms per call and the fast scorer took 0.11 ms. Parity on 10,000 random and edge-case rows, and on the real artifact, is within 1e-9. Combined evaluation after the scorer change stayed at precision 0.867 and episode recall 1.000.

## Per-stage ingest timing (after the scorer and Redis overlap)

Two hundred sequential POSTs from inside the backend container, one worker, timing on:

| stage | p50 ms |
| --- | ---: |
| validate | 1.55 |
| db_flush | 1.55 |
| rules | 0.71 |
| features | 0.52 |
| ml_score | 0.29 |
| db_commit | 3.06 |
| publish | 0.39 |

Rules and features now run together; their p50 values overlap, so they do not add. ML score fell from 10.34 ms to 0.29 ms. DB commit is the largest remaining stage.

## Shared device instead of a graph database

A fraud ring is several accounts that share a device inside a day. The live signal is a distinct-account count on `device_id`, which Redis already stores well as a sorted set in event time. The case file only needs the connected component around the open alert, and a small union-find over those sets is enough. A graph database would add a second store, a second failure mode and a cache that can go stale after resolve, without changing the rule.

The threshold is 3 accounts. Two accounts on a family tablet stay quiet. The simulator also places a few households of four on one device, so the rule produces some legitimate false positives. Those are the cost of catching rings that no single account shows. Ring-episode recall with and without the rule is in `docs/evaluation.md`.

On the regenerated held-out window, combined F1 rose from 0.705 to 0.728 and episode recall stayed at 1.000. Precision fell (rules 0.948 to 0.841, combined 0.867 to 0.787) and the rules F1 slipped from 0.680 to 0.667, mostly from household false positives and from ring payments that other rules never saw. The shared-device rule is what catches the ring episodes: 11/11 with it, 0/11 without it.
