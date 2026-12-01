"""109: lib/plane_item (AC9, Q3, Q5)."""

import pytest

from workcell.lib.plane_item import completed_at, description, key, parse_key


@pytest.mark.parametrize("value, found", [
    ("2026-11-30T09:15:42Z", "2026-11-30T09:15:42Z"),
    ("2026-11-30T09:15:42+00:00", "2026-11-30T09:15:42Z"),
    ("2026-11-30T11:15:42+02:00", "2026-11-30T09:15:42Z"),
    ("2026-11-30T09:15:42.123456Z", "2026-11-30T09:15:42Z"),
    ("2026-11-30T09:15:42", "2026-11-30T09:15:42Z"),  # naive: UTC
    ("2026-11-30", "2026-11-30T00:00:00Z"),  # date only: midnight UTC
    (None, None), (5, None), ("", None), ("garbage", None),
    ("0001-01-01T00:00:00+01:00", None), ("9999-12-31T23:59:59-01:00", None),  # out of range in UTC
])
def test_completed_at(value, found):  # 131 AC4, AC5, Q3
    assert completed_at(value) == found


def test_key_round_trip():  # AC9, Q3
    k = key("acme", "p-1", "item-7")
    assert k == "plane:acme/p-1/item-7"
    assert parse_key(k) == ("acme", "p-1", "item-7")
    assert parse_key("github:o/r#1") is None and parse_key(None) is None and parse_key("plane:a/b") is None


def test_description():  # AC9, Q5
    assert description("Fix it\n\n", "ENG", 12) == "Fix it\n\nPlane work item: ENG-12"
    assert description("  \n", "ENG", 3) == "Plane work item: ENG-3"
    assert description(None, "ENG", 3) == "Plane work item: ENG-3"
