"""144: lib/audit.py, the work-done audit's filename and Markdown (AC6–AC11)."""

from workcell.lib.audit import filename, report


def row(id, title="t", done_at="2026-11-28T10:00:00Z", module=None, pr_url=None):
    return {"id": id, "title": title, "done_at": done_at, "module": module, "pr_url": pr_url}


def test_filename_is_safe():  # AC6, Q2
    assert filename("My App/v2", 7, "2026-11-30") == "My-App-v2-audit-7d-2026-11-30.md"
    assert filename("workcell", 1, "2026-11-30") == "workcell-audit-1d-2026-11-30.md"
    assert filename("../..", 30, "2026-11-30") == "project-audit-30d-2026-11-30.md"
    assert filename('a"b\r\nc', 3, "2026-11-30") == "a-b-c-audit-3d-2026-11-30.md"


def test_heading_and_counts_line():  # AC7, Q3
    rows = [row(1, module="feature"), row(2, module="feature"), row(3, module="bug"), row(4)]
    lines = report("workcell", 7, rows, "2026-11-23", "2026-11-30").splitlines()
    assert lines[0] == "# workcell: work done in the last 7 days"
    assert lines[1] == "2026-11-23 → 2026-11-30 · 4 closed: 1 bug, 2 feature, 1 no module"
    assert report("w", 1, [row(1)], "2026-11-29", "2026-11-30").splitlines()[0] == "# w: work done in the last 1 day"


def test_sections_by_module_name_then_no_module():  # AC8, Q7
    rows = [row(1), row(2, module="feature"), row(3, module="Bug"), row(4, module="api")]
    text = report("w", 30, rows, "2026-10-31", "2026-11-30")
    sections = [line for line in text.splitlines() if line.startswith("## ")]
    assert sections == ["## api (1)", "## Bug (1)", "## feature (1)", "## No module (1)"]
    assert text.splitlines()[1].endswith("4 closed: 1 api, 1 Bug, 1 feature, 1 no module")
    only = report("w", 30, [row(1, module="api")], "2026-10-31", "2026-11-30")
    assert "No module" not in only and "no module" not in only


def test_newest_first_and_pr_link():  # AC9
    rows = [row(1, "Old", "2026-11-20T09:00:00Z", "api"),
            row(2, "New", "2026-11-29T09:00:00Z", "api", "https://github.com/me/w/pull/71"),
            row(3, "Mid", "2026-11-25T09:00:00Z", "api")]
    lines = report("w", 30, rows, "2026-10-31", "2026-11-30").splitlines()
    i = lines.index("## api (3)")
    assert lines[i + 1:i + 4] == [
        "- #2 New · done 2026-11-29 · PR https://github.com/me/w/pull/71",
        "- #3 Mid · done 2026-11-25",
        "- #1 Old · done 2026-11-20",
    ]


def test_title_newlines_collapse():  # AC10, Q6
    text = report("w", 7, [row(5, "Fix\r\nthe  login\n\nflow\n")], "2026-11-23", "2026-11-30")
    assert "- #5 Fix the  login flow · done 2026-11-28" in text.splitlines()


def test_empty_window():  # AC11
    assert report("w", 7, [], "2026-11-23", "2026-11-30") == \
        "# w: work done in the last 7 days\nNo tasks closed in the last 7 days.\n"
    assert report("w", 1, [], "2026-11-29", "2026-11-30").endswith("No tasks closed in the last 1 day.\n")
