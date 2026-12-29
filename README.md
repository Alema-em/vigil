# Vigil

Live demo: [https://alema-em.github.io/vigil/](https://alema-em.github.io/vigil/). It is a recorded replay of the simulator.

Vigil scores card payments as they arrive. Four Redis-backed rules and a calibrated IsolationForest produce a 0–100 risk, medium and high scores become alerts, and a ledger dashboard follows the live stream.

![Paper theme dashboard](docs/dashboard.png)

## What it detects

| Rule | Catches |
| --- | --- |
| Velocity | more than 5 payments on one card in 120 seconds |
| Impossible travel | two payments too far apart for the time between them |
| Amount outlier | a payment more than 3 standard deviations above the account mean |
| Shared device | more than 3 accounts on one device in 24 hours |

The forest scores six features built from the account and card history. Its raw score is percentile-ranked against held-out normal traffic so a typical payment stays near zero and only the tail reaches the medium alert line.

## Architecture

```mermaid
flowchart LR
    S[Simulator] -->|POST /transactions| A[FastAPI]
    A --> P[(Postgres)]
    A --> R[Rule engine]
    A --> M[Calibrated IsolationForest]
    R <--> C[(Redis)]
    A -->|alert JSON| C
    C -->|vigil:alerts| W[WebSocket /ws/alerts]
    D[Dashboard :8080] -->|/api| A
    D -->|/ws/alerts| W
    W --> D
```

Ingest writes the payment, rule results and any alert in one commit, then publishes the alert on Redis. Each API process runs one subscriber and fans messages out to its WebSocket clients. The dashboard loads `GET /alerts` on connect and merges by id, because the socket is live-only.

## Run it

Requires Docker.

```
make up        # Postgres, Redis, API, dashboard on :8080
make dataset   # 200 accounts, 30 simulated days
make train     # fit the forest, write the model, restart the API
make demo      # 100 accounts, 5 days, 15 tx/s
```

Open http://localhost:8080. `make frontend-dev` serves the same UI on port 5173. `make loadtest` runs the stepped ingest benchmark against port 8000.

## Results

Held-out window: days 22–30 of a 30-day, 200-account dataset (6322 transactions, 574 fraud, 81 episodes). Medium alert threshold: risk ≥ 40.

| mode | precision | recall | F1 | FPR (normals) | episode recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| rules | 0.841 | 0.552 | 0.667 | 0.010 | 0.938 |
| combined | 0.787 | 0.678 | 0.728 | 0.018 | 1.000 |

Combined catches all 81 held-out episodes, including the five that rules missed. Ring-episode recall is 1.000 with the shared-device rule and 0.000 without it. Full tables: [docs/evaluation.md](docs/evaluation.md).

Ingest throughput on an Intel Core Ultra 5 125H, 15.6 GB RAM, Docker Desktop with WSL2. Mixed simulator traffic, 15 seconds per step. After rows are the median of three runs.

| setup | target tx/s | achieved tx/s | p95 ms | kept up |
| --- | ---: | ---: | ---: | --- |
| reload, 1 worker, before tuning | 50 | 17.51 | 15070 | no |
| bench override, 1 worker, before scorer | 50 | 40.25 | 3332 | no |
| bench override, 4 workers, before scorer | 50 | 49.85 | 150 | yes |
| bench override, 4 workers, before scorer | 100 | 35.84 | 14855 | no |
| bench override, 1 worker | 100 | 99.68 | 119.84 | 2/3 |
| bench override, 4 workers | 100 | 99.73 | 85.37 | yes |
| bench override, 4 workers | 200 | 89.12 | 12566.24 | no |

Four workers keep up at 100 tx/s. With 1 worker, only two of three runs kept up at 100 tx/s. Both fall behind at 200. These rows include the shared-device rule. Details and the per-change table: [docs/decisions.md](docs/decisions.md).

## Design decisions

The forest is unsupervised because live labels arrive late. Calibration and the noisy-or blend are written up in [docs/decisions.md](docs/decisions.md). A supervised HistGradientBoosting model is reported only as a labeled ceiling.

## Limitations

- All data is synthetic. The fraud patterns come from the same simulator used to design the rules and features.
- Rule thresholds were set by hand. The forest was calibrated on one validation window.
- There is no authentication. Every route is open on the host the process binds to.
- The stack is single-node: one Postgres, one Redis, one API service.
- The detector needs account history. New accounts are flagged often, so the demo replay starts after a warm-up period.

## Roadmap

- [x] Ingest API and storage
- [x] Rules engine: velocity, impossible travel, amount outlier, shared device
- [x] Event-time simulator with labeled fraud patterns
- [x] Calibrated IsolationForest, noisy-or risk, held-out evaluation
- [x] Live alert stream, alerts API and dashboard
- [x] Load test, CI and published benchmarks
- [x] Shared-device rule, fraud rings and linked accounts in the case file

## Layout

```
backend/app/         API, rules, ML scoring, alerts
backend/simulator/   traffic and fraud pattern generator
frontend/            live ledger dashboard
loadtest/            stepped ingest benchmark
docs/                architecture, evaluation, decisions
```
