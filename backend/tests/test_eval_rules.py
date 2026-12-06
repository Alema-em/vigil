"""Metric helpers and the eval script on a tiny hand-made example."""

from uuid import UUID, uuid4

import pytest

from scripts.eval_rules import compute_metrics, load_labels, render_table, safe_div


def test_safe_div() -> None:
    assert safe_div(1, 2) == 0.5
    assert safe_div(1, 0) is None


def test_perfect_scores() -> None:
    a, b = uuid4(), uuid4()
    metrics = compute_metrics(flagged={a, b}, fraud={a, b})
    assert metrics.precision == 1.0
    assert metrics.recall == 1.0
    assert metrics.f1 == 1.0
    assert metrics.true_positives == 2
    assert metrics.false_positives == 0
    assert metrics.false_negatives == 0


def test_handmade_confusion_matrix() -> None:
    """Two fraud caught, one fraud missed, one false alarm."""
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
    assert metrics.f1 == pytest.approx(2 / 3)


def test_zero_fraud_and_zero_flags() -> None:
    metrics = compute_metrics(flagged=set(), fraud=set(), universe={uuid4()})
    assert metrics.precision is None
    assert metrics.recall is None
    assert metrics.f1 is None


def test_pattern_recall_only_universe() -> None:
    caught, missed, other = uuid4(), uuid4(), uuid4()
    pattern = {caught, missed}
    flagged = {caught, other}
    metrics = compute_metrics(flagged=flagged, fraud=pattern, universe=pattern)
    assert metrics.recall == pytest.approx(0.5)
    assert metrics.true_positives == 1
    assert metrics.false_negatives == 1
    # FP outside the pattern universe must not count.
    assert metrics.false_positives == 0


def test_load_labels(tmp_path) -> None:
    path = tmp_path / "labels.jsonl"
    tx = uuid4()
    other = uuid4()
    path.write_text(
        f'{{"tx_id": "{tx}", "is_fraud": true, "pattern": "burst"}}\n'
        f'{{"tx_id": "{other}", "is_fraud": false, "pattern": null}}\n',
        encoding="utf-8",
    )
    rows = load_labels(path)
    assert len(rows) == 2
    assert rows[0]["pattern"] == "burst"
    assert UUID(str(rows[0]["tx_id"])) == tx


def test_load_labels_rejects_bad_rows(tmp_path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text('{"is_fraud": true}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="missing"):
        load_labels(path)


def test_render_table_includes_sections() -> None:
    overall = compute_metrics(flagged={uuid4()}, fraud={uuid4()})
    text = render_table(
        overall,
        [("velocity", overall)],
        [("burst", overall)],
    )
    assert "Overall" in text
    assert "Per rule" in text
    assert "Per fraud pattern" in text
    assert "velocity" in text
    assert "burst" in text


async def test_load_ground_truth_round_trip(tmp_path) -> None:
    from datetime import UTC, datetime
    from decimal import Decimal

    from sqlalchemy import select

    from app.db import (
        GroundTruthRow,
        RuleResultRow,
        TransactionRow,
        create_tables,
        dispose_engine,
        get_session_factory,
        init_engine,
    )
    from scripts.eval_rules import evaluate, load_ground_truth

    init_engine("sqlite+aiosqlite:///:memory:")
    await create_tables()
    try:
        fraud_id, normal_id = uuid4(), uuid4()
        path = tmp_path / "labels.jsonl"
        path.write_text(
            "\n".join(
                [
                    json_line(fraud_id, True, "burst"),
                    json_line(normal_id, False, None),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        assert await load_ground_truth(path) == 2
        async with get_session_factory()() as session:
            session.add_all(
                [
                    TransactionRow(
                        id=fraud_id,
                        card_id="c",
                        account_id="a",
                        merchant_id="m",
                        merchant_category="grocery",
                        amount=Decimal("10.00"),
                        currency="USD",
                        lat=0,
                        lon=0,
                        device_id="d",
                        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
                    ),
                    TransactionRow(
                        id=normal_id,
                        card_id="c2",
                        account_id="a2",
                        merchant_id="m",
                        merchant_category="grocery",
                        amount=Decimal("10.00"),
                        currency="USD",
                        lat=0,
                        lon=0,
                        device_id="d",
                        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
                    ),
                    RuleResultRow(
                        transaction_id=fraud_id,
                        name="velocity",
                        triggered=True,
                        score=1.0,
                        reason="burst",
                    ),
                    RuleResultRow(
                        transaction_id=normal_id,
                        name="velocity",
                        triggered=False,
                        score=0.0,
                        reason="ok",
                    ),
                ]
            )
            await session.commit()
            rows = (await session.execute(select(GroundTruthRow))).scalars().all()
        assert {row.tx_id for row in rows} == {fraud_id, normal_id}
        overall, per_rule, per_pattern = await evaluate()
        assert overall.true_positives == 1
        assert overall.false_positives == 0
        assert overall.false_negatives == 0
        assert per_rule[0][0] == "velocity"
        assert per_pattern[0][0] == "burst"
        assert per_pattern[0][1].recall == 1.0
    finally:
        await dispose_engine()


def json_line(tx_id: UUID, is_fraud: bool, pattern: str | None) -> str:
    import json

    return json.dumps({"tx_id": str(tx_id), "is_fraud": is_fraud, "pattern": pattern})
