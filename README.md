# Vigil

A real-time fraud monitor for card payments. Every payment is checked as it arrives against three rules and a calibrated IsolationForest anomaly score. A traffic simulator with labeled fraud patterns lets the stack be measured, not just demonstrated.

Status: work in progress. Ingest, rules, simulator, calibrated ML scoring, alerts and the dashboard are done. Linked accounts and the load test are next.

## What it detects

| Rule | Catches |
| --- | --- |
| Velocity | too many payments on one card in a short window |
| Impossible travel | two payments too far apart for the time between them |
| Amount outlier | a payment far above the account's normal spend |

The forest adds signal on quieter patterns the rules miss (local takeover, low-and-slow). Details are in [docs/architecture.md](docs/architecture.md).

## Architecture

```mermaid
flowchart LR
    S[Simulator] -->|POST /transactions| A[FastAPI]
    A --> P[(Postgres)]
    A --> R[Rule engine]
    A --> M[Calibrated IsolationForest]
    R <--> C[(Redis)]
    R --> P
    M --> P
```

- FastAPI with async SQLAlchemy and Postgres for storage
- Redis holds the sliding windows and running statistics the rules need
- Risk uses noisy-or: `risk = round(100 * (1 - (1 - max_rule) * (1 - 0.6 * anomaly)))`

## Run it

Requires Docker.

```
make up             # Postgres, Redis, API and dashboard on :8080
make dataset        # 200 accounts, 30 simulated days, labeled fraud
make train          # fit forest on days 1–14; calibrate on 15–21
make eval-combined  # rules / ML / combined / supervised on days 22–30
make demo           # 100 accounts, 5 days, 15 tx/s, live alerts
make down
```

Open http://localhost:8080 for the ledger. `make frontend-dev` serves the same UI on port 5173 against the API on 8000.

`make reset` clears the database and Redis between runs. `make sim` / `make eval` are smaller smoke runs.

Tests and lint run outside Docker:

```
cd backend
pip install -e ".[dev]"
pytest
ruff check .
make frontend-test
```

## Results

Held-out evaluation on the 30-day dataset (200 accounts, seed 7, ~2% fraud rate). Forest fit on days 1–14 normals, calibrated on days 15–21 normals, scored on days 22–30 (6233 transactions, 485 fraud, 70 episodes). Medium alert threshold: risk ≥ 40.

| mode | precision | recall | F1 | FPR (normals) | episode recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| rules | 0.948 | 0.530 | 0.680 | 0.002 | 0.914 |
| combined | 0.867 | 0.594 | 0.705 | 0.008 | 1.000 |

Combined catches all 70 held-out episodes, including the six that rules missed (`account_takeover_local`, `low_and_slow`). Transaction precision stays above 0.85. With 70 episodes a perfect score still leaves real uncertainty, so read it as strong evidence and not as a guarantee. A supervised HistGradientBoosting baseline on the same features plus rule scores reaches precision 0.993 / episode recall 1.0 and is reported only as a labeled ceiling — see [docs/decisions.md](docs/decisions.md).

Full tables, ML operating points at 0.5/1/2% FPR, and per-pattern episode recall: [docs/evaluation.md](docs/evaluation.md).

![ML-only precision–recall on the held-out window](docs/pr_curve.png)

## Limitations

- All data is synthetic. The fraud patterns come from the same simulator that was used to design the rules and features, so these numbers show the system works on known patterns and say little about real card fraud.
- Real transaction streams have noisier customers, delayed labels and fraud that adapts to the detectors.
- Rule thresholds were set by hand and the forest was not tuned beyond one calibration window.

## Roadmap

- [x] Ingest API and storage
- [x] Rules engine: velocity, impossible travel, amount outlier
- [x] Event-time simulator with labeled fraud patterns and an evaluation script
- [x] Calibrated IsolationForest, noisy-or risk, and held-out evaluation
- [x] Live alert stream over WebSocket and an alerts API
- [x] Dashboard
- [ ] Linked-account graph and fraud ring detection
- [ ] Load test, CI and published benchmarks

## Layout

```
backend/app/         API, models, rules, ML scoring, alerts
backend/simulator/   traffic and fraud pattern generator
backend/scripts/     evaluation and alert watcher
backend/tests/       pytest suite
frontend/            live ledger dashboard
docs/                architecture, evaluation, decisions
models/              trained IsolationForest + calibration
```
