"""TasksRepo.lock(): SQLite's write lock, and the writes that take it (035 AC12, AC13)."""

import sqlite3
from contextlib import closing

import pytest
from conftest import sql

from workcell import config, db
from workcell.repositories.tasks import TasksRepo

H = {"X-Requested-By": "fctl"}
ROUND = {"base_sha": "abc1234", "patch": "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y\n"}


def test_lock_takes_the_write_lock():  # 035 AC12
    db.init()
    with closing(db.connect()) as first, \
            closing(sqlite3.connect(config.data_dir() / "factory.db", timeout=0)) as second:
        TasksRepo(first).lock()
        with pytest.raises(sqlite3.OperationalError):
            second.execute("BEGIN IMMEDIATE")
        first.commit()
        second.execute("BEGIN IMMEDIATE")
        second.rollback()


@pytest.fixture
def locks(monkeypatch):
    """TasksRepo.lock swapped for a wrapper that counts its calls."""
    calls, lock = [], TasksRepo.lock

    def counted(self):
        calls.append(1)
        return lock(self)

    monkeypatch.setattr(TasksRepo, "lock", counted)
    return calls


def project(client, path="/code/api"):
    body = {"path": path, "workspace": "personal", "name": "api", "default_branch": "main"}
    return client.post("/api/projects/connect", json=body, headers=H).json()["id"]


def done_task(project_id, ago, status="done", hours=False):
    """A task whose done_at is `ago` days (or hours) back from now, None for NULL."""
    done_at = None if ago is None else (
        sql("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)", (f"-{ago} {'hours' if hours else 'days'}",))[0][0])
    return sql("INSERT INTO tasks (project_id, title, status, position, done_at, created_at, updated_at)"
               " VALUES (?, 't', ?, 1, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z') RETURNING id",
               (project_id, status, done_at))[0][0]


def closed(project_id, days):
    with closing(db.connect()) as conn:
        return {r[0] for r in TasksRepo(conn).closed(project_id, days)}


def test_closed_windows(client):  # 144 AC1
    pid = project(client)
    h2, d2, d5, d20, d40 = done_task(pid, 2, hours=True), done_task(pid, 2), done_task(pid, 5), \
        done_task(pid, 20), done_task(pid, 40)
    assert closed(pid, 1) == {h2}
    assert closed(pid, 3) == {h2, d2}
    assert closed(pid, 7) == {h2, d2, d5}
    assert closed(pid, 30) == {h2, d2, d5, d20}
    assert d40 not in closed(pid, 30)


def test_closed_needs_done_and_done_at(client):  # 144 AC2
    pid = project(client)
    done_task(pid, None)
    done_task(pid, 1, status="review", hours=True)
    assert all(closed(pid, n) == set() for n in (1, 3, 7, 30))


def test_closed_only_the_project(client):  # 144 AC3
    pid, other = project(client), project(client, "/code/web")
    mine = done_task(pid, 1, hours=True)
    done_task(other, 1, hours=True)
    assert closed(pid, 1) == {mine}


def test_writes_that_lock(client, locks):  # 035 AC13
    def locked(method, url, body) -> int:
        before = len(locks)
        r = client.request(method, url, json=body, headers=H)
        assert r.status_code < 300, r.text
        return len(locks) - before

    connect = {"path": "/code/api", "workspace": "personal", "name": "api", "default_branch": "main"}
    project = client.post("/api/projects/connect", json=connect, headers=H).json()["id"]
    before = len(locks)
    r = client.post(f"/api/projects/{project}/tasks", json={"title": "t"}, headers=H)
    assert r.status_code == 201, r.text
    counts = {"create task": len(locks) - before}
    t = f"/api/tasks/{r.json()['id']}"
    for name, method, url, body in [
        ("PATCH", "PATCH", t, {"spec_md": "s"}),
        ("submit round", "POST", f"{t}/rounds", ROUND),  # standalone: now in review · human_review
        ("PUT verdict", "PUT", f"{t}/rounds/latest/verdicts/code", {"verdict": "PASS"}),
        ("POST comment", "POST", f"{t}/comments", {"author": "code", "body_md": "c"}),
        ("POST decision", "POST", f"{t}/decision", {"decision": "APPROVE"}),
        ("request changes", "POST", f"{t}/request-changes", {"body_md": "fix"}),  # standalone: no run
        ("submit again", "POST", f"{t}/rounds", ROUND),
        ("approve", "POST", f"{t}/approve", {}),
    ]:
        counts[name] = locked(method, url, body)
    assert counts == {
        "create task": 1, "PATCH": 1, "submit round": 1, "PUT verdict": 0, "POST comment": 0, "POST decision": 0,
        "request changes": 1, "submit again": 1, "approve": 1,
    }
