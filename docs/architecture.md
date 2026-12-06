# Architecture

Vigil scores every card payment as it arrives and stores the result next to the transaction.

```
simulator -> POST /transactions -> Postgres (transaction)
                                -> rule engine (Redis state) -> Postgres (rule results)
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

Design points:

- **Event time, not wall-clock time.** Windows and speeds use the transaction timestamp, so replayed history behaves like live traffic.
- **Judge, then update.** The amount rule compares a payment with a baseline that excludes it. Otherwise a large outlier would raise its own baseline and hide itself.
- **Atomic state updates.** The velocity window runs in one MULTI/EXEC. The running mean and variance (Welford) and the last-location swap run as Lua scripts, so two concurrent payments on one card cannot corrupt each other's state.
- **Out-of-order payments.** An older payment is checked without overwriting a newer stored location.
- **Redis down does not lose payments.** The transaction is committed first. If the rules fail, the transaction is kept with no rule results and the error is logged.
- **Std floor.** The standard deviation is floored at 10 percent of the mean so an account with near-identical payments does not trigger on a one-cent difference.

## Simulator

`backend/simulator` generates traffic in simulated time. Each account has a home city, a spend range, a few usual merchants and one or two devices, and makes 2 to 6 payments a day. Events from all accounts are merged into one queue by timestamp, so every card's payments arrive in order whatever the replay speed. Four fraud patterns are injected and labeled: card testing, account takeover, burst and impossible travel. A given seed reproduces the same accounts, events and timestamps.

## Storage

Postgres tables: `transactions`, `rule_results` (one row per rule per transaction) and `ground_truth` (labels loaded by the evaluation script).
