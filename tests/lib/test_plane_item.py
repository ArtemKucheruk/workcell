"""109: lib/plane_item (AC9, Q3, Q5)."""

import pytest

from workcell.lib.plane_item import (assignee, avatar, completed_at, description, key, member_name, module,
                                     parse_key)

API = "https://plane.example.com"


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


# --- 132: the first assignee ---------------------------------------------------------------------


@pytest.mark.parametrize("value, api, found", [
    ("https://cdn.example/a.png", API, "https://cdn.example/a.png"),
    ("http://cdn.example/a.png", API, "http://cdn.example/a.png"),
    ("/api/assets/v2/x.png", API, "https://plane.example.com/api/assets/v2/x.png"),
    ("/api/assets/v2/x.png", "https://plane.example.com/prefix/api", "https://plane.example.com/api/assets/v2/x.png"),
    ("javascript:alert(1)", API, None), ("data:image/png;base64,iVBORw0KGgo=", API, None),
    ("//evil.example/x.png", API, None), ("ftp://files.example/x.png", API, None), ("x.png", API, None),
    ("", API, None), (None, API, None), (5, API, None), (["https://a/b.png"], API, None),
])
def test_avatar(value, api, found):  # 132 AC9
    assert avatar(value, api) == found


@pytest.mark.parametrize("member, found", [
    ({"display_name": "ana", "first_name": "Ana", "last_name": "Lee"}, "ana"),
    ({"display_name": "  ", "first_name": " Ana ", "last_name": "Lee"}, "Ana Lee"),
    ({"first_name": "Ana", "last_name": ""}, "Ana"),
    ({"display_name": None, "first_name": "", "last_name": " "}, None),
    ({"email": "ana@example.com"}, None),
])
def test_member_name(member, found):  # 132 AC3, AC13
    assert member_name(member) == found


def test_assignee_blank_name_drops_avatar():  # 132 AC3
    members = {"m-1": {"id": "m-1", "display_name": "", "avatar_url": "https://cdn.example/a.png"}}
    assert assignee({"assignees": ["m-1"]}, members, API) == (None, None)


def test_assignee_avatar_fallback():  # 132 AC9: avatar_url first, else avatar; a bad URL keeps the name
    members = {"a": {"id": "a", "display_name": "ana", "avatar_url": "", "avatar": "/x.png"},
               "b": {"id": "b", "display_name": "bo", "avatar_url": "javascript:alert(1)", "avatar": "/x.png"}}
    assert assignee({"assignees": ["a"]}, members, API) == ("ana", "https://plane.example.com/x.png")
    assert assignee({"assignees": ["b"]}, members, API) == ("bo", None)


NAMES = {"l-bug": "Bug", "l-feat": " feature ", "l-fe": "Frontend"}
MODULES = [{"id": 2, "name": "feature"}, {"id": 1, "name": "bug"}]  # for_project's order: by name, not id


@pytest.mark.parametrize("labels, found", [
    (["l-bug"], 1), (["l-feat"], 2), (["l-bug", "l-feat"], 1), (["l-feat", "l-bug"], 1),  # AC2–AC4
    (["l-fe"], None), ([], None), (None, None), ("l-bug", None),  # AC5
    (["l-unknown"], None), ([5, None, ["l-bug"]], None), (["l-unknown", "l-feat"], 2),  # AC6
    ([{"id": "l-bug"}], 1), ([{"id": "l-x", "name": " FEATURE"}], 2), ([{"id": "l-bug", "name": "feature"}], 1),
    ([{"name": "Bug"}], 1), ([{"id": 5, "name": "Frontend"}], None), ([{"id": "l-x"}], None),  # AC7
])
def test_module(labels, found):  # 143 AC16
    assert module({"labels": labels}, NAMES, MODULES) == found
    assert module({}, NAMES, MODULES) is None


def test_module_no_modules():  # 143 Q5
    assert module({"labels": ["l-bug"]}, NAMES, []) is None
