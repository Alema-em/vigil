"""Metric helpers and the eval script on a tiny hand-made example."""

from uuid import UUID, uuid4

import pytest

from scripts.eval_rules import load_labels, render_table
from scripts.metrics_lib import compute_metrics, episode_metrics, safe_div


def test_safe_div() -> None:
    assert safe_div(1, 2) == 0.5
    assert safe_div(1, 0) is None


def test_perfect_scores() -> None:
    a, b = uuid4(), uuid4()
    metrics = compute_metrics(flagged={a, b}, fraud={a, b})
    assert metrics.precision == 1.0
    assert metrics.recall == 1.0
    assert metrics.f1 == 1.0


def test_handmade_confusion_matrix() -> None:
    tp1, tp2, fn, fp, tn = (uuid4() for _ in range(5))
    fraud = {tp1, tp2, fn}
    flagged = {tp1, tp2, fp}
    universe = {tp1, tp2, fn, fp, tn}
    metrics = compute_metrics(flagged=flagged, fraud=fraud, universe=universe)
    assert metrics.true_positives == 2
    assert metrics.false_positives == 1
    assert metrics.false_negatives == 1
    assert metrics.precision == pytest.approx(2 / 3)
    assert metrics.recall == pytest.approx(2 / 3)


def test_episode_caught_if_any_transaction_flagged() -> None:
    a, b, c = uuid4(), uuid4(), uuid4()
    members = {"ep1": {a, b}, "ep2": {c}}
    metrics = episode_metrics(
        flagged_txs={b}, episode_members=members, fraud_episodes=members.keys()
    )
    assert metrics.true_positives == 1
    assert metrics.false_negatives == 1
    assert metrics.recall == pytest.approx(0.5)


def test_load_labels(tmp_path) -> None:
    path = tmp_path / "labels.jsonl"
    tx = uuid4()
    other = uuid4()
    path.write_text(
        f'{{"tx_id": "{tx}", "is_fraud": true, "pattern": "burst", "episode_id": "ep_1"}}\n'
        f'{{"tx_id": "{other}", "is_fraud": false, "pattern": null, "episode_id": null}}\n',
        encoding="utf-8",
    )
    rows = load_labels(path)
    assert len(rows) == 2
    assert rows[0]["episode_id"] == "ep_1"
    assert UUID(str(rows[0]["tx_id"])) == tx


def test_render_table_includes_episode_section() -> None:
    overall = compute_metrics(flagged={uuid4()}, fraud={uuid4()})
    ep = episode_metrics(
        flagged_txs=set(), episode_members={"ep": {uuid4()}}, fraud_episodes=["ep"]
    )
    text = render_table(overall, [("velocity", overall)], [("burst", overall)], [("burst", ep)], ep)
    assert "episode-level" in text.lower()
    assert "burst" in text
