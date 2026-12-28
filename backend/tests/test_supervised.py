"""Supervised reference model helpers."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from app.db import GroundTruthRow, TransactionRow
from app.ml.features import FEATURE_NAMES
from app.ml.supervised import SUPERVISED_FEATURE_NAMES, episode_start_times


def test_supervised_feature_names_exclude_leakage() -> None:
    forbidden = {"episode_id", "pattern", "is_fraud"}
    assert forbidden.isdisjoint(SUPERVISED_FEATURE_NAMES)
    assert "rule_velocity" in SUPERVISED_FEATURE_NAMES
    assert "rule_geo" in SUPERVISED_FEATURE_NAMES
    assert "rule_amount" in SUPERVISED_FEATURE_NAMES
    assert "rule_shared_device" in SUPERVISED_FEATURE_NAMES
    assert len(SUPERVISED_FEATURE_NAMES) == len(FEATURE_NAMES) + 4


def _tx(tx_id, *, day: int) -> TransactionRow:
    return TransactionRow(
        id=tx_id,
        card_id="card_1",
        account_id="acc_1",
        merchant_id="mer_1",
        merchant_category="grocery",
        amount=Decimal("10.00"),
        currency="USD",
        lat=40.0,
        lon=-73.0,
        device_id="dev_1",
        timestamp=datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=day),
    )


def test_episode_start_times_uses_earliest_tx() -> None:
    early_id = uuid4()
    late_id = uuid4()
    normal_id = uuid4()
    txs = {
        early_id: _tx(early_id, day=5),
        late_id: _tx(late_id, day=8),
        normal_id: _tx(normal_id, day=3),
    }
    truth = {
        early_id: GroundTruthRow(
            tx_id=early_id,
            is_fraud=True,
            pattern="velocity_burst",
            episode_id="ep_a",
        ),
        late_id: GroundTruthRow(
            tx_id=late_id,
            is_fraud=True,
            pattern="velocity_burst",
            episode_id="ep_a",
        ),
        normal_id: GroundTruthRow(
            tx_id=normal_id,
            is_fraud=False,
            pattern=None,
            episode_id=None,
        ),
    }
    starts = episode_start_times(truth, txs)
    assert starts == {"ep_a": datetime(2024, 1, 6, tzinfo=UTC)}
