"""109: a Plane work item's `tasks.import_key` (`plane:<slug>/<project id>/<item id>`) and an imported task's
description (docs/data-model-and-api.md §5.1); 131: its `completed_at` as a `done_at`; 132: its first assignee's
name and avatar URL; 143: its module from its labels. Pure."""

import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

KEY = re.compile(r"plane:([^/\s]+)/([^/\s]+)/([^/\s]+)")


def key(slug: str, project_id: str, item_id: str) -> str:
    return f"plane:{slug}/{project_id}/{item_id}"


def parse_key(import_key: str | None) -> tuple[str, str, str] | None:
    """Q3: (slug, project id, item id) of a `plane:` key; None for any other key, or none."""
    found = KEY.fullmatch(import_key) if import_key else None
    return (found[1], found[2], found[3]) if found else None


def description(text: str | None, identifier: str, sequence_id: int) -> str:
    """AC9, Q5: `description_stripped` right-stripped, a blank line, then the source line; only that line when the
    description is empty."""
    body = (text or "").rstrip()
    line = f"Plane work item: {identifier}-{sequence_id}"
    return f"{body}\n\n{line}" if body else line


def completed_at(value) -> str | None:
    """131 AC4, AC5, Q3: Plane's `completed_at` in db.now()'s `%Y-%m-%dT%H:%M:%SZ`, in UTC (a naive value is taken
    as UTC, and a date-only value is midnight UTC); None when it is missing, not a string, unparseable, or out of
    range once converted to UTC, so the caller falls back to the sync time."""
    if not isinstance(value, str):
        return None
    try:
        found = datetime.fromisoformat(value)
        found = found.replace(tzinfo=UTC) if found.tzinfo is None else found.astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    return found.strftime("%Y-%m-%dT%H:%M:%SZ")


def avatar(value, api_url: str) -> str | None:
    """132 AC9: an http(s) URL as-is; a `/path` against the API URL's origin (its own path dropped); anything else
    (`javascript:`, `data:`, `//host`, `ftp:`, a bare `x.png`, a non-string) None. The browser hotlinks it."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    try:
        parts, origin = urlsplit(value), urlsplit(api_url)
    except ValueError:
        return None
    if parts.scheme.lower() in ("http", "https") and parts.netloc:
        return value
    if (not parts.scheme and value.startswith("/") and not value.startswith("//")
            and origin.scheme.lower() in ("http", "https") and origin.netloc):
        return f"{origin.scheme}://{origin.netloc}{value}"
    return None


def member_name(member: dict) -> str | None:
    """132 AC3, AC13: `display_name`, else first + last name, stripped; None when both are blank. Never the email."""
    shown = member.get("display_name")
    if isinstance(shown, str) and shown.strip():
        return shown.strip()
    parts = [member.get(k) for k in ("first_name", "last_name")]
    return " ".join(p.strip() for p in parts if isinstance(p, str) and p.strip()) or None


def assignee(item: dict, members: dict[str, dict], api_url: str) -> tuple[str | None, str | None]:
    """132 AC2–AC6, AC9: (name, avatar URL) of the item's first assignee: an id, or (AC5) a member object, looked up
    in `members` by id, else the object's own fields. (None, None) with no assignee, an unknown id, or no name."""
    found = item.get("assignees")
    if not isinstance(found, list) or not found:
        return None, None
    first = found[0]
    if isinstance(first, dict):
        member = (members.get(first["id"]) if isinstance(first.get("id"), str) else None) or first
    else:
        member = members.get(first) if isinstance(first, str) else None
    name = member_name(member) if isinstance(member, dict) else None
    if name is None:
        return None, None
    url = member.get("avatar_url")
    return name, avatar(url if isinstance(url, str) and url else member.get("avatar"), api_url)


def module(item: dict, labels: dict[str, str], modules) -> int | None:
    """143 AC2–AC7, Q3: the id of the project module (rows with `id`, `name`) named like one of the item's labels,
    trimmed and case-folded in Python; the lowest id on several matches; None with none. A label is an id looked up
    in `labels` (id → name), or (AC7) an object looked up by its id, else named by its own `name`. Unknown ids and
    non-string entries are ignored."""
    found = item.get("labels")
    if not isinstance(found, list):
        return None
    names = set()
    for entry in found:
        if isinstance(entry, dict):
            name = labels.get(entry["id"]) if isinstance(entry.get("id"), str) else None
            name = entry.get("name") if name is None else name
        else:
            name = labels.get(entry) if isinstance(entry, str) else None
        if isinstance(name, str) and name.strip():
            names.add(name.strip().lower())
    return min((m["id"] for m in modules if m["name"].strip().lower() in names), default=None)
