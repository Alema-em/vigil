# Vigil

A real-time fraud monitor for card payments. Every payment is checked as it arrives against three rules, and the result is stored with the transaction. A traffic simulator with labeled fraud patterns lets the rules be measured, not just demonstrated.

Status: work in progress. The ingest API, rules engine, simulator and evaluation are done. The ML anomaly score, live alert stream and dashboard are next.

## What it detects

| Rule | Catches |
| --- | --- |
| Velocity | too many payments on one card in a short window |
| Impossible travel | two payments too far apart for the time between them |
| Amount outlier | a payment far above the account's normal spend |

Details and design decisions are in [docs/architecture.md](docs/architecture.md).

## Architecture

```mermaid
flowchart LR
    S[Simulator] -->|POST /transactions| A[FastAPI]
    A --> P[(Postgres)]
    A --> R[Rule engine]
    R <--> C[(Redis)]
    R --> P
```

- FastAPI with async SQLAlchemy and Postgres for storage
- Redis holds the sliding windows and running statistics the rules need
- Rules read and update their state atomically, using event time

## Run it

Requires Docker.

```
make up      # Postgres, Redis and the API
make sim     # 50 accounts, 7 simulated days, with injected fraud
make eval    # precision and recall against the labels
make down
```

`make reset` clears the database and Redis between runs.

Tests and lint run outside Docker:

```
cd backend
pip install -e ".[dev]"
pytest
ruff check .
```

## Results so far

Rules only, on a small simulated run (50 accounts, 7 days, seed 42, 5 percent fraud rate):

| | Precision | Recall | F1 |
| --- | --- | --- | --- |
| Any rule triggered | 0.90 | 0.68 | 0.78 |

The rules miss the quieter patterns: a card-testing sequence whose final large payment is not much above the account's history, and the first leg of a takeover that looks normal on its own. Those are the target for the ML score.

## Roadmap

- [x] Ingest API and storage
- [x] Rules engine: velocity, impossible travel, amount outlier
- [x] Event-time simulator with labeled fraud patterns and an evaluation script
- [ ] Isolation Forest anomaly score and a combined risk score
- [ ] Live alert stream over WebSocket and an alerts API
- [ ] Dashboard
- [ ] Linked-account graph and fraud ring detection
- [ ] Load test, CI and published benchmarks

## Layout

```
backend/app/         API, models, rules engine
backend/simulator/   traffic and fraud pattern generator
backend/scripts/     evaluation
backend/tests/       pytest suite
docs/                architecture notes
```
