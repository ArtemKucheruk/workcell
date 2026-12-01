"""144: a project's work-done audit, the Markdown report of its tasks closed in the last N days, by module
(docs/data-model-and-api.md §6.1)."""

import re
from collections.abc import Iterable, Mapping

WINDOWS = (1, 3, 7, 30)
NO_MODULE = "No module"


def filename(project_name: str, days: int, today: str) -> str:
    """144 Q2: each run outside [A-Za-z0-9._-] becomes `-`, ends lose `-` and `.`, `project` when nothing's left."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", project_name).strip("-.") or "project"
    return f"{safe}-audit-{days}d-{today}.md"


def window(days: int) -> str:
    """144 Q3: `1 day`, else `N days`."""
    return f"{days} day" if days == 1 else f"{days} days"


def one_line(title: str) -> str:
    """144 Q6: each run of CR/LF becomes one space; the ends are stripped."""
    return re.sub(r"[\r\n]+", " ", title).strip()


def report(project_name: str, days: int, rows: Iterable[Mapping], start: str, today: str) -> str:
    """144 AC7–AC11: `rows` have id, title, done_at, pr_url, and module (None with none). Q7: sections by module
    name, case-insensitive, then No module; newest `done_at` first within one. Q4: dates are `done_at`'s UTC day."""
    heading = f"# {project_name}: work done in the last {window(days)}"
    groups: dict[str | None, list] = {}
    for row in rows:
        groups.setdefault(row["module"], []).append(row)
    if not groups:
        return f"{heading}\nNo tasks closed in the last {window(days)}.\n"
    order = sorted((m for m in groups if m is not None), key=lambda m: (m.casefold(), m))
    if None in groups:
        order.append(None)
    counts = ", ".join(f"{len(groups[m])} {m or NO_MODULE.lower()}" for m in order)
    total = sum(len(g) for g in groups.values())
    lines = [heading, f"{start} → {today} · {total} closed: {counts}"]
    for m in order:
        lines += ["", f"## {m or NO_MODULE} ({len(groups[m])})"]
        for row in sorted(groups[m], key=lambda r: (r["done_at"], r["id"]), reverse=True):
            pr = f" · PR {row['pr_url']}" if row["pr_url"] else ""
            lines.append(f"- #{row['id']} {one_line(row['title'])} · done {row['done_at'][:10]}{pr}")
    return "\n".join(lines) + "\n"
