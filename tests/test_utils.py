from datetime import date, datetime, timezone
from decimal import Decimal

from app.utils import serialize


def test_serialize_converts_timestamps_to_ist():
    row = {
        "utc": datetime(2026, 12, 13, 20, 0, tzinfo=timezone.utc),
        "naive": datetime(2026, 12, 13, 20, 0),
        "day": date(2026, 12, 13),
        "amount": Decimal("10.50"),
        "name": "x",
    }
    assert serialize(row) == {
        "utc": "2026-12-14T01:30:00+05:30",
        "naive": "2026-12-14T01:30:00+05:30",
        "day": "2026-12-13",
        "amount": 10.5,
        "name": "x",
    }
