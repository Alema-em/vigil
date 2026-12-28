# Architecture

Vigil scores every card payment as it arrives and stores the result next to the transaction.

```
simulator -> POST /transactions -> Postgres (transaction)
                                -> rule engine (Redis state) -> Postgres (rule results)
                                -> calibrated forest -> risk 0-100
                                -> alert row if medium or high
                                -> Redis pub/sub vigil:alerts -> WebSocket clients
```

## Transaction

| Field | Notes |
| --- | --- |
| id | UUID, unique. A repeated id returns 409 and never touches rule state |
| card_id, account_id | a card belongs to one account |
| merchant_id, merchant_category | |
| amount, currency | decimal with at most 2 places, positive |
| lat, lon | location of the payment |
| device_id | device used for the payment |
| timestamp | timezone-aware, stored as UTC |

## Rules

Each rule returns a result with a name, a triggered flag, a score from 0 to 1 and a readable reason. Scores are 0.5 at the threshold and reach 1.0 at twice the threshold. All thresholds are environment variables (see `backend/app/config.py`).

| Rule | Triggers when | State in Redis |
| --- | --- | --- |
| velocity | more than 5 payments on one card in 120 s | sorted set per card, score is event time |
| geo | implied speed above 900 km/h over more than 100 km | last location and time per card |
| amount | amount is more than 3 standard deviations above the account mean, after at least 10 earlier payments | count, mean and M2 per account |
| shared device | more than 3 distinct accounts on one device in 24 hours | sorted set per device and reverse set per account, score is event time |

Design points:

- **Event time, not wall-clock time.** Windows and speeds use the transaction timestamp, so replayed history behaves like live traffic.
- **Judge, then update.** The amount rule compares a payment with a baseline that excludes it. Otherwise a large outlier would raise its own baseline and hide itself.
- **Atomic state updates.** The velocity window runs in one MULTI/EXEC. The running mean and variance (Welford), the last-location swap and the shared-device window run as Lua scripts, so two concurrent payments cannot corrupt each other's state.
- **Shared device.** The judged count includes the current account. A device used by two household accounts stays under the limit of 3. Linking walks the same Redis sets on `GET /alerts/{id}` and returns the connected component when it has two or more accounts. Nothing is cached.
- **Out-of-order payments.** An older payment is checked without overwriting a newer stored location.
- **Redis down does not lose payments.** Rules and scoring run, then one commit writes the transaction, rule results and any alert. If the rules fail, the transaction is kept with no rule results and the error is logged. A crash before that commit rolls the payment back.
- **Std floor.** The standard deviation is floored at 10 percent of the mean so an account with near-identical payments does not trigger on a one-cent difference.

## Risk score

Rules and the ML anomaly score are combined with noisy-or so they corroborate each other:

```
ml_signal = 0.6 * anomaly_score
risk = round(100 * (1 - (1 - max_rule_score) * (1 - ml_signal)))
```

Levels: low < 40, medium 40–69, high ≥ 70. ML alone can reach medium (anomaly ≈ 0.67 → risk 40) but not high (anomaly 1.0 → risk 60). A rule hit plus a moderate ML signal reaches high.

## ML anomaly score

An IsolationForest is fit on normal traffic from days 1–14. Raw scores (`−decision_function`) are percentile-ranked against held-out normals from days 15–21 (never against the fit window). The empirical CDF maps to a 0–1 anomaly score so the 99th percentile of validation normals → 0.5 and the 99.9th → 0.9. Sorted calibration scores are stored next to the model. A missing model scores every transaction as 0 and logs a warning. Live ingest and offline evaluation call the same `AnomalyModel.anomaly_score`.

A supervised HistGradientBoostingClassifier (six features plus the four rule scores) is trained only as a labeled reference ceiling. Production stays unsupervised because real systems have scarce labels. See `docs/decisions.md`.

## Simulator

`backend/simulator` generates traffic in simulated time. Each account has a home city, a spend range, a few usual merchants and one or two devices, and makes 2 to 6 payments a day. Events from all accounts are merged into one queue by timestamp, so every card's payments arrive in order whatever the replay speed. Fraud patterns are injected and labeled (card testing, account takeover, velocity burst, impossible travel, quieter variants, and fraud rings). A ring uses 4 to 8 accounts, one or two shared devices and a few shared merchants over a few hours, and is labeled with a `ring_id`. Some normal accounts share a family tablet (two accounts) or a household device (four accounts). A given seed reproduces the same accounts, events and timestamps.

## Alerts

An alert is any transaction whose combined risk is medium or high. There is one alert per transaction. Alert ids are a bigint identity, so the feed paginates by id rather than by the simulated event timestamp.

Reasons are the triggered rule strings, plus up to two feature reasons when the anomaly score is at least 0.5. Feature reasons compare the live vector with the mean and standard deviation of the training normals stored in the model artifact. An older artifact without those stats still loads; ML reasons then fall back to a single generic sentence.

`GET /alerts` returns `{items, next_cursor}` with keyset pagination (`id` below the cursor, newest first). Filters: `level` and `status`. `GET /alerts/{id}` adds the full payment, rule results, anomaly score, the account's previous 20 payments, and `linked_accounts` when the payment sits in a shared-device component of size 2 or more. `POST /alerts/{id}/resolve` accepts `true_positive` or `false_positive` and is idempotent.

`GET /stats` uses `ingested_at` (arrival time) for rates and the last-minute window. Event timestamps are simulated and are not used for those counters.

## Live stream

After the alert row is committed, the backend publishes `{"type":"alert","v":1,"data":{...}}` on Redis channel `vigil:alerts`. A publish failure is logged and does not change the ingest response.

Each backend process runs one Redis subscriber and fans messages out to its WebSocket clients on `/ws/alerts`. Each client has a queue of about 100 messages. A slow client drops its oldest messages and receives `{"type":"lagged"}`. The server sends `{"type":"ping"}` every 20 seconds.

The stream is live-only. A reconnecting client calls `GET /alerts` and merges by id. Missed messages are recovered from that list, not from the socket.

## Demo build

`VITE_DEMO=1` builds the same dashboard as a static site. The API client and the alert stream read `frontend/public/demo/replay.json` in the browser: alerts emit on the recorded offsets, list, detail and stats come from memory, and Confirm fraud or Mark legitimate update that memory only. Components still call the same client functions. `make demo-data` writes the replay file from a seeded simulator run scored by the live stack. The first five simulated days warm account history and are left out of the replay, so playback starts after cold start. Vite `base` comes from `VITE_BASE` (`/vigil/` on GitHub Pages).

## Auth

This project has no authentication and no login. Every route is open on the local network the process binds to.

## Storage

Postgres tables: `transactions` (includes `risk_score`, `risk_level`, `anomaly_score`, `ingested_at`), `rule_results` (one row per rule per transaction), `alerts` and `ground_truth` (labels loaded by the evaluation script, including `episode_id` and `ring_id`).
