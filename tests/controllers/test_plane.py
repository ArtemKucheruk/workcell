"""109: POST /api/projects/{id}/plane/sync, approve's mark done in Plane, and the API key's secrecy, against
conftest's FakePlane (a local http.server the real adapter talks to)."""

import io
import logging
import sqlite3
import zipfile

import pytest
from conftest import PLANE_KEY, plane_item, sql
from controllers.test_reviews import task_with_rounds

from workcell.handlers import plane as handler

H = {"X-Requested-By": "fctl"}
pytestmark = pytest.mark.usefixtures("no_connect_context")  # 126
BASE = "/api/v1/workspaces/acme/projects/p-1/"
T = "2026-01-01T00:00:00Z"


def connect(client, path="/code/api"):
    r = client.post("/api/projects/connect", headers=H, json={
        "path": path, "workspace": "w", "name": "api", "default_branch": "main"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def configure(client, pid, plane, **extra):
    r = client.patch(f"/api/projects/{pid}", headers=H, json={
        "plane_api_url": plane.url, "plane_workspace": "acme", "plane_project_id": "p-1",
        "plane_api_key": PLANE_KEY} | extra)
    assert r.status_code == 200, r.text


@pytest.fixture
def project(client, plane):
    pid = connect(client)
    configure(client, pid, plane)
    return pid


@pytest.fixture(autouse=True)
def window(monkeypatch):
    """128: a fresh, injected clock per test, so one test's pull doesn't throttle the next."""
    now = [1000.0]
    monkeypatch.setattr(handler, "clock", lambda: now[0])
    handler.LAST.clear()
    yield now
    handler.LAST.clear()


def sync(client, pid, auto=False):
    return client.post(f"/api/projects/{pid}/plane/sync", headers=H, json={"auto": True} if auto else {})


def synced(client, pid) -> dict:
    """A pull's counts; 128 AC8: every non-throttled 200 also says `"throttled": false`."""
    r = sync(client, pid)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out.pop("throttled") is False
    return out


def refused(r, status=409) -> str:
    assert r.status_code == status, r.text
    assert PLANE_KEY not in r.text
    return r.json()["detail"]


def tasks() -> dict[str, tuple]:
    rows = sql("SELECT import_key, title, description_md, status, position,"
               " (SELECT COUNT(*) FROM events WHERE task_id = tasks.id) FROM tasks WHERE import_key IS NOT NULL")
    return {r[0]: r[1:] for r in rows}


def count() -> int:
    return sql("SELECT COUNT(*) FROM tasks")[0][0]


def key(n) -> str:
    return f"plane:acme/p-1/item-{n}"


# --- Sync now (AC6–AC12) ---------------------------------------------------------------------


def test_sync_calls_plane(client, project, plane):  # AC6
    plane.items = [plane_item(n) for n in range(1, 4)]
    assert synced(client, project) == {"new": 3, "updated": 0, "skipped": 0}
    paths = [r["path"] for r in plane.requests]
    assert paths == [BASE, BASE + "states/", BASE + "states/", BASE + "states/", BASE + "work-items/",
                     BASE + "work-items/", BASE + "members/", BASE + "labels/"]  # 6 states and 3 items, 2 a page;
    # 132 AC1: members; 143 AC1: labels
    assert plane.requests[-3]["query"]["cursor"] == ["2:1:0"] and plane.requests[-3]["query"]["per_page"] == ["100"]
    assert {r["key"] for r in plane.requests} == {PLANE_KEY}


def test_sync_old_server(client, project, plane):  # AC7
    plane.old = True
    plane.items = [plane_item(1)]
    assert synced(client, project) == {"new": 1, "updated": 0, "skipped": 0}
    assert BASE + "issues/" in [r["path"] for r in plane.requests]


def row(n) -> dict:
    cols = ("id", "status", "stage", "branch", "worktree_path", "done_at", "position", "title", "updated_at")
    return dict(zip(cols, sql(f"SELECT {', '.join(cols)} FROM tasks WHERE import_key = ?", (key(n),))[0]))


def app_events(n) -> list[tuple]:
    return sql("SELECT actor, from_status, to_status FROM events WHERE task_id = ? ORDER BY id", (row(n)["id"],))


def test_sync_state_groups(client, project, plane):  # AC8; 131 AC1
    plane.states.append({"id": "s-c", "group": "cancelled", "sequence": 7})
    plane.items = [plane_item(5, "s-u"), plane_item(2, "s-b"), plane_item(3, "s-s"), plane_item(4, "s-d"),
                   plane_item(6, "s-t"), plane_item(7, "gone"), plane_item(8, "s-c")]
    assert synced(client, project) == {"new": 4, "updated": 0, "skipped": 0}
    assert {n: row(n)["status"] for n in (2, 3, 4, 5)} == {2: "backlog", 3: "in_progress", 4: "done", 5: "backlog"}
    assert all((row(n)["stage"], row(n)["branch"], row(n)["worktree_path"]) == (None,) * 3 for n in (2, 3, 4, 5))
    assert {key(6), key(7), key(8)}.isdisjoint(tasks())
    ids = sql("SELECT import_key FROM tasks WHERE status = 'backlog' ORDER BY position")
    assert [r[0] for r in ids] == [key(2), key(5)]  # ascending sequence_id


def test_sync_skips_non_string_group(client, project, plane):  # 131 AC1: a list or object group is skipped, no 500
    plane.states += [{"id": "s-x", "group": ["started"], "sequence": 8}, {"id": "s-y", "group": {"g": 1}}]
    plane.items = [plane_item(1, "s-x"), plane_item(2, "s-y"), plane_item(3, "s-s")]
    assert synced(client, project) == {"new": 1, "updated": 0, "skipped": 0}
    assert {key(1), key(2)}.isdisjoint(tasks()) and row(3)["status"] == "in_progress"


def test_sync_order_per_column(client, project, plane):  # 131 AC2
    plane.items = [plane_item(9, "s-s"), plane_item(4, "s-s"), plane_item(1)]
    assert synced(client, project) == {"new": 3, "updated": 0, "skipped": 0}
    assert row(4)["position"] < row(9)["position"]
    assert row(1)["position"] == 1.0 and row(4)["position"] == 1.0  # each at the bottom of its own column
    assert app_events(4) == app_events(9) == [("app", None, "in_progress")]
    assert app_events(1) == [("app", None, "backlog")]


def test_started_moves_to_in_progress(client, project, plane):  # 131 AC3
    plane.items = [plane_item(1), plane_item(2, "s-s")]
    synced(client, project)
    plane.items = [plane_item(1, "s-s"), plane_item(2, "s-s")]
    assert synced(client, project) == {"new": 0, "updated": 1, "skipped": 1}
    assert row(1)["status"] == "in_progress" and row(1)["position"] > row(2)["position"]
    assert app_events(1) == [("app", None, "backlog"), ("app", "backlog", "in_progress")]


@pytest.mark.parametrize("completed, done_at", [
    ("2026-11-30T09:15:42.123456Z", "2026-11-30T09:15:42Z"),
    ("2026-11-30T09:15:42+00:00", "2026-11-30T09:15:42Z"),
    ("2026-11-30T11:15:42+02:00", "2026-11-30T09:15:42Z"),
])
def test_completed_moves_to_done(client, project, plane, completed, done_at):  # 131 AC4
    plane.items = [plane_item(1)]
    synced(client, project)
    plane.items = [plane_item(1, "s-d") | {"completed_at": completed}]
    assert synced(client, project) == {"new": 0, "updated": 1, "skipped": 0}
    assert (row(1)["status"], row(1)["done_at"]) == ("done", done_at)
    assert app_events(1)[-1] == ("app", "backlog", "done")


@pytest.mark.parametrize("extra", [{}, {"completed_at": None}, {"completed_at": 5}, {"completed_at": "soon"},
                                   {"completed_at": "0001-01-01T00:00:00+01:00"},
                                   {"completed_at": "9999-12-31T23:59:59-01:00"}])
def test_completed_without_time(client, project, plane, extra):  # 131 AC5
    plane.items = [plane_item(1)]
    synced(client, project)
    plane.items = [plane_item(1, "s-d") | extra]
    assert synced(client, project) == {"new": 0, "updated": 1, "skipped": 0}
    found = row(1)
    assert found["status"] == "done" and found["done_at"] == found["updated_at"]


def test_new_completed_done_at(client, project, plane):  # 131 AC6
    plane.items = [plane_item(1, "s-d") | {"completed_at": "2026-11-30T09:15:42Z"}, plane_item(2, "s-d")]
    assert synced(client, project) == {"new": 2, "updated": 0, "skipped": 0}
    assert row(1)["done_at"] == "2026-11-30T09:15:42Z"
    assert row(2)["done_at"] == row(2)["updated_at"]


@pytest.mark.parametrize("state, status", [("s-s", "in_progress"), ("s-b", "backlog"), ("s-u", "backlog")])
def test_leaving_done_clears_done_at(client, project, plane, state, status):  # 131 AC7
    plane.items = [plane_item(1, "s-d")]
    synced(client, project)
    plane.items = [plane_item(1, state)]
    assert synced(client, project) == {"new": 0, "updated": 1, "skipped": 0}
    assert (row(1)["status"], row(1)["done_at"]) == (status, None)
    assert app_events(1)[-1] == ("app", "done", status)


@pytest.mark.parametrize("moved", ["review", "in_progress", "done"])
def test_plane_wins(client, project, plane, moved):  # 131 AC8
    plane.items = [plane_item(1)]
    synced(client, project)
    sql("UPDATE tasks SET status = ?, stage = 'build' WHERE import_key = ?", (moved, key(1)))
    assert synced(client, project) == {"new": 0, "updated": 1, "skipped": 0}
    assert (row(1)["status"], row(1)["stage"]) == ("backlog", None)
    assert app_events(1)[-1] == ("app", moved, "backlog")


@pytest.mark.parametrize("ran", ["run", "round"])
@pytest.mark.parametrize("state", ["s-s", "s-d", "s-u", "s-b"])
def test_ran_task_untouched(client, project, plane, ran, state):  # 131 AC9
    plane.items = [plane_item(1)]
    synced(client, project)
    tid = row(1)["id"]
    sql("UPDATE tasks SET status = 'review', stage = 'human_review' WHERE id = ?", (tid,))
    if ran == "run":
        sql("INSERT INTO runs (task_id, session_id, status, log_path, started_at) VALUES (?, 's', 'succeeded', 'l', ?)",
            (tid, T))
    else:
        sql("INSERT INTO rounds (task_id, n, trigger, base_sha, created_at) VALUES (?, 1, 'initial', 'abc', ?)",
            (tid, T))
    before, events = row(1), app_events(1)
    plane.items = [plane_item(1, state, name="Renamed") | {"completed_at": "2026-11-30T09:15:42Z"}]
    assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 1}
    assert row(1) == before and app_events(1) == events


def test_done_stays_done(client, project, plane):  # 131 AC10, Q2
    plane.items = [plane_item(1, "s-d") | {"completed_at": "2026-11-30T09:15:42Z"}]
    synced(client, project)
    before = row(1)
    plane.items = [plane_item(1, "s-d") | {"completed_at": "2026-12-01T00:00:00Z"}]
    assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 1}
    assert row(1) == before
    plane.items = [plane_item(1, "s-d", name="Renamed") | {"completed_at": "2026-12-01T00:00:00Z"}]
    assert synced(client, project) == {"new": 0, "updated": 1, "skipped": 0}
    assert (row(1)["title"], row(1)["done_at"]) == ("Renamed", "2026-11-30T09:15:42Z")


def test_ignored_stays_out(client, project, plane):  # 131 AC11
    plane.items = [plane_item(1), plane_item(2)]
    synced(client, project)
    delete_item(client, 1)
    delete_item(client, 2)
    n = count()
    plane.items = [plane_item(1, "s-d") | {"completed_at": "2026-11-30T09:15:42Z"}, plane_item(2, "s-s")]
    assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 2}
    assert count() == n and {key(1), key(2)}.isdisjoint(tasks())


def test_in_progress_from_plane_renders(client, project, plane):  # 131 AC13
    plane.items = [plane_item(1, "s-s")]
    synced(client, project)
    tid = row(1)["id"]
    r = client.get(f"/api/tasks/{tid}")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["stage"]) == ("in_progress", None)
    r = client.get(f"/api/pages/projects/{project}")
    assert r.status_code == 200, r.text
    card = next(c for c in r.json()["columns"]["in_progress"] if c["id"] == tid)
    assert (card["stage"], card["stalled"]) == (None, False)


def test_sync_new_task(client, project, plane):  # AC9
    plane.items = [plane_item(1, name="  Fix login  ", description="Steps\n\n"), plane_item(2, description="")]
    synced(client, project)
    found = tasks()
    assert found[key(1)] == ("Fix login", "Steps\n\nPlane work item: ENG-1", "backlog", 1.0, 1)
    assert found[key(2)] == ("Item 2", "Plane work item: ENG-2", "backlog", 2.0, 1)
    assert sql("SELECT actor, from_status, to_status FROM events") == [("app", None, "backlog")] * 2


def test_resync(client, project, plane):  # AC10
    plane.items = [plane_item(1), plane_item(2), plane_item(3)]
    synced(client, project)
    assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 3}
    started = sql("SELECT id FROM tasks WHERE import_key = ?", (key(3),))[0][0]
    sql("UPDATE tasks SET status = 'in_progress', stage = 'build' WHERE id = ?", (started,))
    sql("INSERT INTO events (task_id, actor, from_status, to_status, created_at) VALUES (?, 'me', 'backlog',"
        " 'in_progress', ?)", (started, T))
    sql("INSERT INTO runs (task_id, session_id, status, log_path, started_at) VALUES (?, 's', 'running', 'l', ?)",
        (started, T))  # 131 AC9: a run, not the status, makes it started
    before = tasks()[key(3)]
    plane.items = [plane_item(1, name="Renamed"), plane_item(2, "s-s"), plane_item(3, name="Renamed too")]
    assert synced(client, project) == {"new": 0, "updated": 2, "skipped": 1}
    assert tasks()[key(1)][0] == "Renamed"
    assert tasks()[key(3)] == before  # started: untouched
    assert tasks()[key(2)][0] == "Item 2" and tasks()[key(2)][2] == "in_progress"  # 131 AC9: started → In progress


def delete_item(client, n):
    tid = sql("SELECT id FROM tasks WHERE import_key = ?", (key(n),))[0][0]
    assert client.delete(f"/api/tasks/{tid}", headers=H).status_code == 204


def test_deleted_task_stays_deleted(client, project, plane):  # 130 AC5
    plane.items = [plane_item(1)]
    synced(client, project)
    delete_item(client, 1)
    n = count()
    assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 1}
    assert key(1) not in tasks() and count() == n


def test_deleted_task_leaves_others(client, project, plane):  # 130 AC7
    plane.items = [plane_item(1), plane_item(2)]
    synced(client, project)
    delete_item(client, 1)
    plane.items = [plane_item(1), plane_item(2, name="Renamed"), plane_item(3)]
    assert synced(client, project) == {"new": 1, "updated": 1, "skipped": 1}
    found = tasks()
    assert key(1) not in found and key(3) in found and found[key(2)][0] == "Renamed"


def test_sync_conflict(client, project, plane):  # AC11
    other = connect(client, "/code/other")
    configure(client, other, plane)
    plane.items = [plane_item(2)]
    synced(client, other)
    plane.items = [plane_item(1), plane_item(2)]
    n = count()
    assert refused(sync(client, project)) == f"{key(2)} is imported in project #{other}"
    assert count() == n


def test_sync_holds_no_lock_during_http(client, project, plane, monkeypatch):  # AC11
    seen = []
    real = handler.Plane.items

    def items(self, *args):
        from workcell import db
        conn = db.connect()
        conn.execute("PRAGMA busy_timeout = 100")
        conn.execute("BEGIN IMMEDIATE")  # "database is locked" if sync held the write lock now
        conn.rollback()
        conn.close()
        seen.append(True)
        return real(self, *args)

    monkeypatch.setattr(handler.Plane, "items", items)
    plane.items = [plane_item(1)]
    assert synced(client, project)["new"] == 1 and seen


def test_sync_needs_settings(client, plane):  # AC12
    pid = connect(client)
    configure(client, pid, plane, plane_project_id="")
    assert refused(sync(client, pid)) == ("Plane sync needs the API URL, workspace slug, project ID and API key:"
                                          " fill them in project Settings")
    assert plane.requests == []


@pytest.mark.parametrize("where, status, code, detail", [
    ("", 401, 409, "Plane refused the API key: check it in project Settings"),
    ("states/", 403, 409, "Plane refused the API key: check it in project Settings"),
    ("", 404, 409, "Plane has no workspace acme or project p-1: check them in project Settings"),
    ("work-items/", 429, 409, "Plane's rate limit was hit: try again in a minute"),
    ("work-items/", 502, 500, f"Plane answered 502 to {BASE}work-items/"),
    ("states/", "html", 500, f"Plane answered 200 to {BASE}states/"),
])
def test_sync_refusals(client, project, plane, where, status, code, detail):  # AC12
    plane.items = [plane_item(1)]
    plane.fail[where] = status
    assert refused(sync(client, project), code) == detail
    assert count() == 0


def test_sync_unreachable(client, plane):  # AC12
    pid = connect(client)
    configure(client, pid, plane, plane_api_url="http://127.0.0.1:9")
    assert refused(sync(client, pid)) == "can't reach http://127.0.0.1:9: check the API URL in project Settings"


def test_sync_unknown_project(client, plane):  # AC12
    assert refused(sync(client, 99), 404) == "Project #99 not found"


# --- 128: the board's auto sync, one pull per project per 30 s ----------------------------------------

THROTTLED = {"new": 0, "updated": 0, "skipped": 0, "throttled": True}


def auto(client, pid) -> dict:
    r = sync(client, pid, auto=True)
    assert r.status_code == 200, r.text
    return r.json()


def test_auto_throttled(client, project, plane, window):  # 128 AC1
    plane.items = [plane_item(1)]
    assert auto(client, project) == {"new": 1, "updated": 0, "skipped": 0, "throttled": False}
    n = len(plane.requests)
    assert n > 0
    window[0] += 29.9
    assert auto(client, project) == THROTTLED
    assert len(plane.requests) == n


def test_auto_after_window(client, project, plane, window):  # 128 AC2, Q8
    auto(client, project)
    n = len(plane.requests)
    window[0] += 30
    assert auto(client, project)["throttled"] is False
    assert len(plane.requests) > n


def test_auto_per_project(client, project, plane):  # 128 AC3
    other = connect(client, "/code/other")
    configure(client, other, plane)
    auto(client, project)
    n = len(plane.requests)
    assert auto(client, other)["throttled"] is False
    assert len(plane.requests) > n


def test_sync_now_ignores_window(client, project, plane):  # 128 AC4
    auto(client, project)
    n = len(plane.requests)
    assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 0}
    assert len(plane.requests) > n


def test_sync_now_starts_window(client, project, plane, window):  # 128 AC5
    synced(client, project)
    n = len(plane.requests)
    window[0] += 10
    assert auto(client, project) == THROTTLED
    assert len(plane.requests) == n


def test_refusal_starts_window(client, project, plane, window):  # 128 AC6
    plane.fail[""] = 401
    assert refused(sync(client, project, auto=True)) == "Plane refused the API key: check it in project Settings"
    n = len(plane.requests)
    assert n == 1
    window[0] += 5
    assert auto(client, project) == THROTTLED
    assert len(plane.requests) == n


def test_auto_race(client, project, plane):  # 128 AC7
    import threading

    from workcell.adapters.plane import Plane
    from workcell.server.deps import transaction
    out, start = [], threading.Barrier(2)

    def run():
        start.wait()
        out.append(handler.sync(transaction, Plane(), project, auto=True).throttled)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(out) == [False, True]
    assert [r["path"] for r in plane.requests].count(BASE) == 1


def test_plain_replies_unchanged(client, project, plane):  # 128 AC8, Q5
    plane.items = [plane_item(1)]
    r = client.post(f"/api/projects/{project}/plane/sync", headers=H)  # no body at all
    assert r.status_code == 200 and r.json() == {"new": 1, "updated": 0, "skipped": 0, "throttled": False}
    r = client.post(f"/api/projects/{project}/plane/sync", headers=H, json={"auto": False, "other": 1})
    assert r.json() == {"new": 0, "updated": 0, "skipped": 1, "throttled": False}
    # refusals keep their 109 codes and details, auto or not
    assert refused(sync(client, 99, auto=True), 404) == "Project #99 not found"
    configure(client, project, plane, plane_project_id="")
    assert refused(sync(client, project, auto=True)).startswith("Plane sync needs")
    # 108's GitHub reply has no `throttled` key
    from workcell.controllers.projects import sync_github_issues
    assert set(sync_github_issues.__annotations__["return"].model_fields) == {"new", "updated", "skipped"}


# --- Mark done in Plane (AC13–AC15) -------------------------------------------------------------


def review_task(pid, import_key=key(7)):
    task, _ = task_with_rounds(pid, branch=None, worktree=None)
    sql("UPDATE tasks SET import_key = ? WHERE id = ?", (import_key, task))
    return task


def approve(client, task):
    r = client.post(f"/api/tasks/{task}/approve", headers=H, json={"body_md": ""})
    assert r.status_code == 200, r.text
    return r.json()


def status(task):
    return sql("SELECT status FROM tasks WHERE id = ?", (task,))[0][0]


def test_mark_done(client, project, plane):  # AC13
    configure(client, project, plane, plane_mark_done=True)
    task = review_task(project)
    out = approve(client, task)
    assert (out["status"], out["plane_warning"]) == ("done", None)
    assert [(r["method"], r["path"], r["body"]) for r in plane.requests] == [
        ("GET", BASE + "states/", None), ("GET", BASE + "states/", None), ("GET", BASE + "states/", None),
        ("PATCH", BASE + "work-items/item-7/", {"state": "s-d"})]  # the lowest sequence in `completed`


def test_mark_done_uses_the_key_project(client, project, plane):  # Q3
    configure(client, project, plane, plane_mark_done=True, plane_project_id="p-other")
    task = review_task(project)
    assert approve(client, task)["plane_warning"] is None
    assert plane.requests[-1]["path"] == BASE + "work-items/item-7/"


@pytest.mark.parametrize("setup, detail", [
    (lambda p: p.fail.update({"work-items/item-7/": 401}), "Plane refused the API key: check it in project Settings"),
    (lambda p: p.fail.update({"states/": 429}), "Plane's rate limit was hit: try again in a minute"),
    (lambda p: setattr(p, "states", [s for s in p.states if s["group"] != "completed"]),
     "Plane project has no completed state"),
])
def test_mark_done_failure_keeps_done(client, project, plane, setup, detail):  # AC14
    configure(client, project, plane, plane_mark_done=True)
    setup(plane)
    task = review_task(project)
    out = approve(client, task)
    assert out["status"] == "done" and out["plane_warning"] == f"Approved, but Plane wasn't updated: {detail}"
    assert status(task) == "done"


def test_mark_done_unreachable(client, project, plane):  # AC14
    configure(client, project, plane, plane_mark_done=True, plane_api_url="http://127.0.0.1:9")
    task = review_task(project)
    assert approve(client, task)["plane_warning"] == ("Approved, but Plane wasn't updated: can't reach"
                                                      " http://127.0.0.1:9: check the API URL in project Settings")
    assert status(task) == "done"


def test_no_mark_done(client, project, plane):  # AC15
    off = review_task(project)
    assert approve(client, off)["plane_warning"] is None  # plane_mark_done off
    configure(client, project, plane, plane_mark_done=True)
    for import_key in (None, "github:o/r#1", "factory:job-1"):
        assert approve(client, review_task(project, import_key))["plane_warning"] is None
    assert plane.requests == []


# --- Docs (AC21) ------------------------------------------------------------------------------------


def test_docs():  # AC21
    from pathlib import Path
    root = Path(__file__).parents[2]
    api = (root / "docs/data-model-and-api.md").read_text()
    for text in ("plane_api_url TEXT", "plane_mark_done INTEGER NOT NULL DEFAULT 0", "plane:<slug>/<project id>/",
                 "POST /api/projects/12/plane/sync", "plane_key_set", '"plane_warning":null'):
        assert text in api, text
    ui = (root / "docs/ui.md").read_text()
    assert "**Plane** (109)" in ui and "`plane_warning`" in ui
    mvp = (root / "docs/MVP.md").read_text()
    assert "Plane sync (109) is the one outbound call" in mvp and "- Plane sync (109): project Settings'" in mvp
    assert "Approved, but Plane wasn't updated" in (root / "src/workcell/fctl.md").read_text()


def test_docs_groups():  # 131 AC16
    from pathlib import Path
    root = Path(__file__).parents[2]
    api = (root / "docs/data-model-and-api.md").read_text()
    for text in ("started → in_progress", "completed → done", "completed_at", "Plane wins",
                 "cancelled and triage items are not imported"):
        assert text in api, text
    mvp = " ".join((root / "docs/MVP.md").read_text().split())
    assert ("imports a Plane project's backlog, unstarted, started, and completed work items into Backlog, In progress, "
            "and Done") in mvp and "follows its item's column on each sync (Plane wins)" in mvp
    ui = (root / "docs/ui.md").read_text()
    assert "Backlog and unstarted work items become Backlog tasks, started ones In progress, completed ones Done (" in ui


def test_docs_auto_sync():  # 128 AC14
    from pathlib import Path
    root = Path(__file__).parents[2]
    api = (root / "docs/data-model-and-api.md").read_text()
    for text in ('{"auto":true}', '"throttled":true}', '"throttled":false}', "less than 30 s", "failures included",
                 "a backend restart allows one immediate pull"):
        assert text in api, text
    ui = (root / "docs/ui.md").read_text()
    assert "Plane auto sync (128)" in ui and ui.count("`Plane: <detail>`") >= 2
    mvp = (root / "docs/MVP.md").read_text()
    assert "While\n  a project's board is open, it also syncs periodically" in mvp
    assert "no periodic sync, no webhooks" in mvp  # line 44, GitHub's, stays


# --- The key is a secret (AC16) ------------------------------------------------------------------


def test_key_never_leaks(client, project, plane, caplog):  # AC16
    caplog.set_level(logging.DEBUG)
    configure(client, project, plane, plane_mark_done=True)
    plane.items = [plane_item(1)]
    patched = client.patch(f"/api/projects/{project}", headers=H, json={"plane_workspace": "acme"})
    synced(client, project)
    task = sql("SELECT id FROM tasks WHERE import_key = ?", (key(1),))[0][0]
    bodies = [patched.text, client.get(f"/api/pages/projects/{project}").text,
              client.get(f"/api/pages/tasks/{task}").text]
    plane.fail["work-items/"] = 401
    bodies.append(sync(client, project).text)  # a refusal's detail
    del plane.fail["work-items/"]
    review = review_task(project, key(9))
    plane.fail["work-items/item-9/"] = 500
    bodies.append(str(approve(client, review)))  # a warning
    export = client.get(f"/api/tasks/{task}/export")
    assert export.status_code == 200, export.text
    with zipfile.ZipFile(io.BytesIO(export.content)) as z:
        bodies += [z.read(name).decode(errors="replace") for name in z.namelist()]
    assert all(PLANE_KEY not in b for b in bodies)
    assert PLANE_KEY not in caplog.text and all(PLANE_KEY not in str(r.args) for r in caplog.records)


# --- 132: the first assignee's name and avatar ---------------------------------------------------------

ANA = {"id": "m-a", "display_name": "ana", "first_name": "Ana", "last_name": "Lee", "email": "ana@example.com",
       "avatar_url": "https://cdn.example/a.png"}
BO = {"id": "m-b", "display_name": "", "first_name": "Bo", "last_name": "Ng", "email": "bo@example.com",
      "avatar": "/api/assets/v2/b.png"}


def assigned(n) -> tuple:
    return sql("SELECT assignee_name, assignee_avatar_url FROM tasks WHERE import_key = ?", (key(n),))[0]


def test_members_called_once(client, project, plane):  # 132 AC1
    plane.members = [ANA]
    plane.items = [plane_item(n) | {"assignees": ["m-a"]} for n in range(1, 6)]
    synced(client, project)
    paths = [r["path"] for r in plane.requests]
    assert paths.count(BASE + "members/") == 1
    assert paths.index(BASE + "members/") > max(i for i, p in enumerate(paths) if p == BASE + "work-items/")
    assert {r["key"] for r in plane.requests} == {PLANE_KEY}


def test_assignee_stored(client, project, plane):  # 132 AC2
    plane.members = [ANA]
    plane.items = [plane_item(1) | {"assignees": ["m-a"]}]
    synced(client, project)
    assert assigned(1) == ("ana", "https://cdn.example/a.png")


def test_assignee_name_fallback(client, project, plane):  # 132 AC3, AC9: relative avatar against the API URL
    plane.members = [BO, {"id": "m-x", "display_name": " ", "first_name": "", "avatar_url": "https://cdn.example/x"}]
    plane.items = [plane_item(1) | {"assignees": ["m-b"]}, plane_item(2) | {"assignees": ["m-x"]}]
    synced(client, project)
    assert assigned(1) == ("Bo Ng", plane.url + "/api/assets/v2/b.png")
    assert assigned(2) == (None, None)


def test_first_assignee_only(client, project, plane):  # 132 AC4
    plane.members = [ANA, BO]
    plane.items = [plane_item(1) | {"assignees": ["m-a", "m-b"]}]
    synced(client, project)
    assert assigned(1) == ("ana", "https://cdn.example/a.png")


@pytest.mark.parametrize("entry", [{"id": "m-a"}, {"id": "m-z", "display_name": "ana",
                                                   "avatar_url": "https://cdn.example/a.png"}])
def test_assignee_object(client, project, plane, entry):  # 132 AC5: looked up by id, else its own fields
    plane.members = [ANA]
    plane.items = [plane_item(1) | {"assignees": [entry]}]
    synced(client, project)
    assert assigned(1) == ("ana", "https://cdn.example/a.png")


@pytest.mark.parametrize("extra", [{}, {"assignees": []}, {"assignees": "m-a"}, {"assignees": None},
                                   {"assignees": ["m-unknown", "m-a"]}, {"assignees": [5]}])
def test_no_assignee(client, project, plane, extra):  # 132 AC6
    plane.members = [ANA]
    plane.items = [plane_item(1) | extra]
    synced(client, project)
    assert assigned(1) == (None, None)


def test_assignee_cleared_and_changed(client, project, plane):  # 132 AC7
    plane.members = [ANA, BO]
    plane.items = [plane_item(1) | {"assignees": ["m-a"]}]
    synced(client, project)
    plane.items = [plane_item(1) | {"assignees": []}]
    synced(client, project)
    assert assigned(1) == (None, None)
    plane.items = [plane_item(1) | {"assignees": ["m-b"]}]
    synced(client, project)
    assert assigned(1)[0] == "Bo Ng"


@pytest.mark.parametrize("status", [403, 404])
def test_members_forbidden_degrades(client, project, plane, status):  # 132 AC8
    plane.members = [ANA]
    plane.items = [plane_item(1) | {"assignees": ["m-a"]}]
    synced(client, project)
    plane.fail["members/"] = status
    plane.items = [plane_item(1, name="Renamed") | {"assignees": ["m-a"]}, plane_item(2) | {"assignees": ["m-a"]}]
    assert synced(client, project) == {"new": 1, "updated": 1, "skipped": 0}
    assert row(1)["title"] == "Renamed" and assigned(1) == assigned(2) == (None, None)


@pytest.mark.parametrize("status, code", [(401, 409), (429, 409), (502, 500), ("html", 500)])
def test_members_errors_fail(client, project, plane, status, code):  # 132 AC8
    plane.members = [ANA]
    plane.items = [plane_item(1) | {"assignees": ["m-a"]}]
    synced(client, project)
    plane.fail["members/"] = status
    plane.items = [plane_item(1, name="Renamed"), plane_item(2)]
    refused(sync(client, project), code)
    assert count() == 1 and row(1)["title"] == "Item 1" and assigned(1) == ("ana", "https://cdn.example/a.png")


def test_members_non_list_fails(client, project, plane):  # 132 AC8
    plane.members = {"detail": "odd"}
    plane.items = [plane_item(1)]
    assert refused(sync(client, project), 500) == f"Plane answered no results list to {BASE}members/"
    assert count() == 0


def test_members_unreachable_fails(client, project, plane, monkeypatch):  # 132 AC8
    from workcell.domain.errors import Conflict

    def members(self, url, *args):
        raise Conflict(f"can't reach {url}: check the API URL in project Settings")

    monkeypatch.setattr(handler.Plane, "members", members)
    plane.items = [plane_item(1)]
    assert refused(sync(client, project)).startswith("can't reach")
    assert count() == 0


@pytest.mark.parametrize("ran", ["run", "round"])
def test_started_keeps_assignee(client, project, plane, ran):  # 132 AC10
    plane.members = [ANA, BO]
    plane.items = [plane_item(1) | {"assignees": ["m-a"]}]
    synced(client, project)
    tid = row(1)["id"]
    if ran == "run":
        sql("INSERT INTO runs (task_id, session_id, status, log_path, started_at) VALUES (?, 's', 'succeeded', 'l', ?)",
            (tid, T))
    else:
        sql("INSERT INTO rounds (task_id, n, trigger, base_sha, created_at) VALUES (?, 1, 'initial', 'abc', ?)",
            (tid, T))
    for assignees in (["m-b"], []):
        plane.items = [plane_item(1) | {"assignees": assignees}]
        assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 1}
        assert assigned(1) == ("ana", "https://cdn.example/a.png")


def test_assignee_change_counts(client, project, plane):  # 132 AC11
    plane.members = [ANA, BO]
    plane.items = [plane_item(1) | {"assignees": ["m-a"]}]
    synced(client, project)
    events = app_events(1)
    plane.items = [plane_item(1) | {"assignees": ["m-b"]}]
    assert synced(client, project) == {"new": 0, "updated": 1, "skipped": 0}
    assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 1}
    assert app_events(1) == events


def test_other_imports_leave_assignee(client, project, plane):  # 132 AC12
    from contextlib import closing

    from workcell import db
    from workcell.handlers.factory_import import upsert
    from workcell.repositories.tasks import TasksRepo
    plane.members = [ANA]
    plane.items = [plane_item(1) | {"assignees": ["m-a"]}]
    synced(client, project)
    with closing(db.connect()) as conn:
        conn.row_factory = sqlite3.Row
        tasks_repo = TasksRepo(conn)
        now = tasks_repo.lock()
        # GitHub issues sync and factory/ imports call upsert without `assignee`
        assert upsert(tasks_repo, project, tasks_repo.by_import_key(key(1)), key(1), "Retitled", "d", "backlog",
                      now)[1] == "updated"
        new = upsert(tasks_repo, project, None, "github:o/r#1", "Issue", "d", "backlog", now)[0]
        conn.commit()
    assert assigned(1) == ("ana", "https://cdn.example/a.png") and row(1)["title"] == "Retitled"
    assert sql("SELECT assignee_name, assignee_avatar_url FROM tasks WHERE id = ?", (new,)) == [(None, None)]
    from pathlib import Path
    root = Path(__file__).parents[2] / "src/workcell/handlers"
    for name in ("github_issues.py", "factory_import.py"):
        assert "assignee=" not in (root / name).read_text().replace("assignee: tuple", ""), name


def test_no_member_email(client, project, plane):  # 132 AC13
    plane.members = [ANA]
    plane.items = [plane_item(1) | {"assignees": ["m-a"]}]
    synced(client, project)
    tid = row(1)["id"]
    stored = sql("SELECT * FROM tasks WHERE id = ?", (tid,))[0]
    assert all("ana@example.com" not in str(v) for v in stored)
    for path in (f"/api/pages/projects/{project}", f"/api/pages/tasks/{tid}", f"/api/tasks/{tid}"):
        assert "ana@example.com" not in client.get(path).text


def test_docs_assignee():  # 132 AC21
    from pathlib import Path
    root = Path(__file__).parents[2]
    api = (root / "docs/data-model-and-api.md").read_text()
    for text in ("assignee_name TEXT,", "assignee_avatar_url TEXT);", "one GET …/members/",
                 "A 403 or 404 on\n  #   members/ isn't a refusal", "132: each card's assignee_name and assignee_avatar_url",
                 "132: task.assignee_name"):
        assert text in api, text
    ui = (root / "docs/ui.md").read_text()
    for text in ("Assigned to <name>", 'referrerpolicy="no-referrer"', "`Assignee: <avatar> <name>`"):
        assert text in ui, text


def test_assignee_on_pages(client, project, plane):  # 132 AC15
    plane.members = [ANA]
    plane.items = [plane_item(1) | {"assignees": ["m-a"]}, plane_item(2)]
    synced(client, project)
    board = client.get(f"/api/pages/projects/{project}").json()
    cards = {c["id"]: c for c in board["columns"]["backlog"]}
    one, two = row(1)["id"], row(2)["id"]
    assert (cards[one]["assignee_name"], cards[one]["assignee_avatar_url"]) == ("ana", "https://cdn.example/a.png")
    assert (cards[two]["assignee_name"], cards[two]["assignee_avatar_url"]) == (None, None)
    page = client.get(f"/api/pages/tasks/{one}").json()["task"]
    assert (page["assignee_name"], page["assignee_avatar_url"]) == ("ana", "https://cdn.example/a.png")
    assert client.get(f"/api/pages/tasks/{two}").json()["task"]["assignee_name"] is None


# --- 143: a task's module from the work item's Plane labels -----------------------------------------------

LABELS = [{"id": "l-bug", "name": "Bug"}, {"id": "l-feat", "name": " FeaTure "}, {"id": "l-fe", "name": "Frontend"}]


@pytest.fixture
def mods(client, project, plane):
    """Project modules `bug` (created first) and `feature`; Plane's labels are LABELS."""
    plane.labels = LABELS
    made = {}
    for name in ("bug", "feature"):
        r = client.post(f"/api/projects/{project}/modules", headers=H, json={"name": name})
        assert r.status_code == 201, r.text
        made[name] = r.json()["id"]
    return made


def moduled(n):
    return sql("SELECT module_id FROM tasks WHERE import_key = ?", (key(n),))[0][0]


def module_rows():
    return sql("SELECT id, name, description_md FROM modules ORDER BY id")


def labelled(n, *labels, **extra):
    return plane_item(n, **extra) | {"labels": list(labels)}


def started(n, ran):
    tid = row(n)["id"]
    if ran == "run":
        sql("INSERT INTO runs (task_id, session_id, status, log_path, started_at) VALUES (?, 's', 'succeeded', 'l', ?)",
            (tid, T))
    else:
        sql("INSERT INTO rounds (task_id, n, trigger, base_sha, created_at) VALUES (?, 1, 'initial', 'abc', ?)",
            (tid, T))


def test_labels_called_once(client, project, plane, mods):  # 143 AC1
    plane.items = [labelled(n, "l-bug") for n in range(1, 6)]
    synced(client, project)
    paths = [r["path"] for r in plane.requests]
    assert paths.count(BASE + "labels/") == 1
    assert paths.index(BASE + "labels/") > max(i for i, p in enumerate(paths) if p == BASE + "work-items/")
    assert {r["key"] for r in plane.requests} == {PLANE_KEY}


def test_labels_paginated(client, project, plane, mods):  # 143 AC1: a `results` answer works too
    plane.labels = {"results": LABELS, "next_page_results": False, "next_cursor": None}
    plane.items = [labelled(1, "l-bug")]
    synced(client, project)
    assert moduled(1) == mods["bug"]


def test_label_sets_module(client, project, plane, mods):  # 143 AC2, AC3
    plane.items = [labelled(1, "l-bug"), labelled(2, "l-feat")]
    synced(client, project)
    assert (moduled(1), moduled(2)) == (mods["bug"], mods["feature"])


@pytest.mark.parametrize("labels", [["l-bug", "l-feat"], ["l-feat", "l-bug"]])
def test_several_matches_lowest_id(client, project, plane, mods, labels):  # 143 AC4
    plane.items = [labelled(1, *labels)]
    synced(client, project)
    assert moduled(1) == mods["bug"]


@pytest.mark.parametrize("extra", [{"labels": ["l-fe"]}, {"labels": []}, {}, {"labels": None},
                                   {"labels": ["l-unknown"]}, {"labels": [5, None]}])
def test_no_matching_label(client, project, plane, mods, extra):  # 143 AC5, AC6
    plane.items = [plane_item(1) | extra]
    synced(client, project)
    assert moduled(1) is None


@pytest.mark.parametrize("entry, found", [({"id": "l-bug"}, "bug"), ({"id": "l-x", "name": " FEATURE"}, "feature"),
                                          ({"id": "l-bug", "name": "feature"}, "bug"), ({"name": "Frontend"}, None)])
def test_label_objects(client, project, plane, mods, entry, found):  # 143 AC7
    plane.items = [plane_item(1) | {"labels": [entry]}]
    synced(client, project)
    assert moduled(1) == (found and mods[found])


def test_label_removed_clears(client, project, plane, mods):  # 143 AC8
    plane.items = [labelled(1, "l-bug")]
    synced(client, project)
    plane.items = [labelled(1)]
    assert synced(client, project) == {"new": 0, "updated": 1, "skipped": 0}
    assert moduled(1) is None


def test_label_changed_and_hand_set(client, project, plane, mods):  # 143 AC9, Q6
    plane.items = [labelled(1, "l-bug"), labelled(2, "l-feat")]
    synced(client, project)
    plane.items = [labelled(1, "l-feat"), labelled(2, "l-feat")]
    synced(client, project)
    assert moduled(1) == mods["feature"]
    for labels, found in ((["l-feat"], mods["feature"]), (["l-fe"], None)):
        r = client.patch(f"/api/tasks/{row(2)['id']}", headers=H, json={"module_id": mods["bug"]})
        assert r.status_code == 200, r.text
        plane.items = [labelled(1, "l-feat"), labelled(2, *labels)]
        synced(client, project)
        assert moduled(2) == found


def test_module_change_counts(client, project, plane, mods):  # 143 AC10
    plane.items = [labelled(1, "l-bug")]
    synced(client, project)
    events = app_events(1)
    plane.items = [labelled(1, "l-feat")]
    assert synced(client, project) == {"new": 0, "updated": 1, "skipped": 0}
    assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 1}
    assert app_events(1) == events


@pytest.mark.parametrize("ran", ["run", "round"])
def test_started_keeps_module(client, project, plane, mods, ran):  # 143 AC11
    plane.items = [labelled(1, "l-bug")]
    synced(client, project)
    started(1, ran)
    for labels in (["l-feat"], []):
        plane.items = [labelled(1, *labels)]
        assert synced(client, project) == {"new": 0, "updated": 0, "skipped": 1}
        assert moduled(1) == mods["bug"]


@pytest.mark.parametrize("status", [403, 404])
def test_labels_forbidden_degrades(client, project, plane, mods, status):  # 143 AC12, Q4
    plane.members = [ANA]
    plane.items = [labelled(1, "l-bug"), labelled(2, "l-feat")]
    synced(client, project)
    before = module_rows()
    plane.fail["labels/"] = status
    plane.items = [labelled(1, "l-feat", name="Renamed") | {"assignees": ["m-a"]}, labelled(2, state="s-s"),
                   plane_item(3) | {"labels": [{"id": "l-bug", "name": "Bug"}]}]
    assert synced(client, project) == {"new": 1, "updated": 2, "skipped": 0}
    assert row(1)["title"] == "Renamed" and row(2)["status"] == "in_progress" and assigned(1)[0] == "ana"
    assert (moduled(1), moduled(2), moduled(3)) == (mods["bug"], mods["feature"], None)
    assert module_rows() == before


@pytest.mark.parametrize("status, code", [(401, 409), (429, 409), (502, 500), ("html", 500)])
def test_labels_errors_fail(client, project, plane, mods, status, code):  # 143 AC13
    plane.items = [labelled(1, "l-bug")]
    synced(client, project)
    before = module_rows()
    plane.fail["labels/"] = status
    plane.items = [labelled(1, "l-feat", name="Renamed"), labelled(2, "l-bug")]
    detail = refused(sync(client, project), code)
    if status == 401:
        assert detail == "Plane refused the API key: check it in project Settings"
    if status == 429:
        assert detail == "Plane's rate limit was hit: try again in a minute"
    assert count() == 1 and row(1)["title"] == "Item 1" and moduled(1) == mods["bug"]
    assert module_rows() == before


def test_labels_non_list_fails(client, project, plane, mods):  # 143 AC13
    plane.labels = {"detail": "odd"}
    plane.items = [labelled(1, "l-bug")]
    assert refused(sync(client, project), 500) == f"Plane answered no results list to {BASE}labels/"
    assert count() == 0


def test_labels_unreachable_fails(client, project, plane, mods, monkeypatch):  # 143 AC13
    from workcell.domain.errors import Conflict

    def labels(self, url, *args):
        raise Conflict(f"can't reach {url}: check the API URL in project Settings")

    monkeypatch.setattr(handler.Plane, "labels", labels)
    plane.items = [labelled(1, "l-bug")]
    assert refused(sync(client, project)).startswith("can't reach")
    assert count() == 0


def test_sync_never_writes_modules(client, project, plane, mods):  # 143 AC14
    before = module_rows()
    plane.labels = LABELS + [{"id": "l-new", "name": "Brand new"}]
    plane.items = [labelled(1, "l-bug"), labelled(2, "l-new", "l-fe"), labelled(3, "l-feat")]
    synced(client, project)
    plane.items = [labelled(1), labelled(2, "l-new"), labelled(3, "l-bug")]
    synced(client, project)
    assert module_rows() == before


def test_docs_modules():  # 143 AC17
    from pathlib import Path
    root = Path(__file__).parents[2]
    api = (root / "docs/data-model-and-api.md").read_text()
    for text in ("# 143: after members, one GET …/labels/", "trimmed and\n  #   case-insensitive",
                 "the lowest module id on several matches; no match → NULL", "Written by the title's rule",
                 "A 403 or 404 on labels/ isn't a refusal", "every existing task keeps its module_id",
                 "Sync never creates, renames, or deletes modules"):
        assert text in api, text
    ui = (root / "docs/ui.md").read_text()
    assert "A Plane label with a module's name sets that module on the task (143; item 19)." in ui
    assert "- Plane sync (143): a Plane label with a module's name sets that module on the task" in ui
