import json
import os
import socket
import urllib.parse

import pytest
from conftest import git, write

from workcell.cli.main import main

from ..conftest import PROJECT, Terminal, fctl, reply, requests

CONNECTED = {"id": 3, "created": True, "url": "http://127.0.0.1:4545/projects/3"}
DETACHED = "fctl: can't tell the default branch: no origin/HEAD and HEAD is detached\n"


@pytest.fixture
def connect_server(server):
    server.reply = (200, "application/json", json.dumps(CONNECTED).encode())
    return server


def sent_body(server):
    assert len(server.requests) == 1
    method, path, _, body = server.requests[0]
    assert (method, path) == ("POST", "/api/projects/connect")
    return json.loads(body)


def test_connect_clone(connect_server, tmp_path, monkeypatch, capsys):  # AC31
    src = tmp_path / "src"
    git(tmp_path, "init", "-q", "-b", "trunk", str(src))
    git(src, "commit", "-q", "--allow-empty", "-m", "init")
    origin = tmp_path / "origin.git"
    git(tmp_path, "clone", "-q", "--bare", str(src), str(origin))
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(origin), str(clone))
    git(clone, "switch", "-q", "-c", "feature")
    monkeypatch.chdir(clone)
    main(["connect", "--workspace", "personal", "--test-cmd", "pytest -q"])
    assert sent_body(connect_server) == {
        "path": os.path.realpath(clone), "workspace": "personal", "name": "clone",
        "remote_url": str(origin), "default_branch": "trunk", "test_cmd": "pytest -q",
    }
    assert capsys.readouterr().out == f"Connected clone (personal) → {CONNECTED['url']}\n"


def test_connect_without_test_cmd(connect_server, repo, monkeypatch):  # AC32
    monkeypatch.chdir(repo)
    main(["connect", "--workspace", "personal"])
    assert sent_body(connect_server)["test_cmd"] is None


def test_connect_no_origin(connect_server, repo, monkeypatch):  # AC33
    git(repo, "switch", "-q", "-c", "dev")
    monkeypatch.chdir(repo)
    main(["connect", "--workspace", "personal"])
    body = sent_body(connect_server)
    assert body["remote_url"] is None
    assert body["default_branch"] == "dev"


def test_connect_from_worktree(connect_server, repo, monkeypatch):  # AC34
    worktree = repo / ".claude" / "worktrees" / "x"
    git(repo, "worktree", "add", "-q", "-b", "factory/x", str(worktree))
    monkeypatch.chdir(worktree)
    main(["connect", "--workspace", "personal"])
    body = sent_body(connect_server)
    assert (body["path"], body["name"]) == (os.path.realpath(repo), "repo")
    assert body["default_branch"] == "main"


def test_connect_from_subdirectory(connect_server, repo, monkeypatch):  # AC35
    sub = repo / "src" / "pkg"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    main(["connect", "--workspace", "personal"])
    assert sent_body(connect_server)["path"] == os.path.realpath(repo)


def test_connect_outside_repo(connect_server, tmp_path, monkeypatch, capsys):  # AC36
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))  # never find a repo above it
    monkeypatch.chdir(nowhere)
    with pytest.raises(SystemExit) as e:
        main(["connect", "--workspace", "personal"])
    assert e.value.code == 1
    assert capsys.readouterr().err == f"fctl: not inside a git repository: {os.getcwd()}\n"
    assert connect_server.requests == []


def test_connect_detached_head(connect_server, repo, monkeypatch, capsys):  # AC37
    git(repo, "switch", "-q", "--detach")
    monkeypatch.chdir(repo)
    with pytest.raises(SystemExit) as e:
        main(["connect", "--workspace", "personal"])
    assert e.value.code == 1
    assert capsys.readouterr().err == DETACHED
    assert connect_server.requests == []


def test_connect_requires_workspace(connect_server, repo, monkeypatch, capsys):  # AC38
    monkeypatch.chdir(repo)
    with pytest.raises(SystemExit) as e:
        main(["connect"])
    assert e.value.code == 2
    assert capsys.readouterr().err.startswith("usage: fctl connect")
    assert connect_server.requests == []


@pytest.mark.parametrize("name", ["factory/backlog.md", "factory/board.json"])
def test_connect_syncs_factory(server, repo, monkeypatch, capsys, name):  # 058 BE28, Q13, Q14
    write(repo, {name: "x"})
    server.replies = [reply(CONNECTED), imported(("001-a", 12, True, 0, 0), ("002-b", 13, True, 0, 0),
                                                 ("003-c", 14, False, 1, 0), skipped=3)]
    monkeypatch.chdir(repo)
    main(["connect", "--workspace", "personal"])
    assert [r[:2] for r in requests(server)] == [("POST", "/api/projects/connect"),
                                                 ("POST", "/api/projects/3/import-factory")]
    assert requests(server)[1][2] == {}
    assert capsys.readouterr().out == (f"Connected repo (personal) → {CONNECTED['url']}\n"
                                       "Synced factory/: 2 new, 1 updated, 3 skipped\n")


def test_connect_without_factory_files(connect_server, repo, monkeypatch, capsys):  # 058 BE29
    write(repo, {"factory/notes.md": "unrelated", "factory/backlog.md/x": "a folder, not the file"})
    monkeypatch.chdir(repo)
    main(["connect", "--workspace", "personal"])
    sent_body(connect_server)  # exactly one request
    assert capsys.readouterr().out == f"Connected repo (personal) → {CONNECTED['url']}\n"


def test_connect_sync_refused(server, repo, monkeypatch, capsys):  # 058 BE30, Q13
    write(repo, {"factory/board.json": "{not json"})
    server.replies = [reply(CONNECTED), reply({"detail": "factory/board.json isn't valid JSON"}, 422)]
    monkeypatch.chdir(repo)
    with pytest.raises(SystemExit) as e:
        main(["connect", "--workspace", "personal"])
    assert e.value.code == 1
    assert capsys.readouterr() == (f"Connected repo (personal) → {CONNECTED['url']}\n",
                                   "fctl: 422 factory/board.json isn't valid JSON\n")


# --- 126: the Context: line -----------------------------------------------------------

CARD = {"item_id": 9, "task_id": None, "reason": None}


def test_connect_context_card_line(server, repo, monkeypatch, capsys):  # 126 AC8: before the Synced line
    write(repo, {"factory/backlog.md": "x"})
    server.replies = [reply(CONNECTED | {"context": CARD}), imported(skipped=0)]
    monkeypatch.chdir(repo)
    main(["connect", "--workspace", "personal"])
    assert capsys.readouterr().out == (f"Connected repo (personal) → {CONNECTED['url']}\n"
                                       "Context: added CLAUDE.md\n"
                                       "Synced factory/: 0 new, 0 updated, 0 skipped\n")


@pytest.mark.parametrize("reason, line", [
    (None, "Context: no CLAUDE.md; added #12 Finish setting up project context"),
    ("/r/CLAUDE.md: card over 16 KB",
     "Context: CLAUDE.md not taken (/r/CLAUDE.md: card over 16 KB); added #12 Finish setting up project context"),
])
def test_connect_context_task_line(server, repo, monkeypatch, capsys, reason, line):  # 126 AC9
    server.reply = (200, "application/json", json.dumps(
        CONNECTED | {"context": {"item_id": None, "task_id": 12, "reason": reason}}).encode())
    monkeypatch.chdir(repo)
    main(["connect", "--workspace", "personal"])
    assert capsys.readouterr().out == f"Connected repo (personal) → {CONNECTED['url']}\n{line}\n"


def test_connect_existing_no_context_line(server, repo, monkeypatch, capsys):  # 126 AC10
    server.reply = (200, "application/json", json.dumps(CONNECTED | {"created": False, "context": None}).encode())
    monkeypatch.chdir(repo)
    main(["connect", "--workspace", "personal"])
    assert capsys.readouterr().out == f"Connected repo (personal) → {CONNECTED['url']}\n"


# --- fctl context, fctl context set (033) --------------------------------------------


def lookup(repo):
    return ("GET", "/api/projects?" + urllib.parse.urlencode({"path": os.path.realpath(repo)}), None)


def saved(text):
    return reply({"context_md": text, "context_html": "", "bytes": len(text.encode()), "max_bytes": 16384})


def test_context_prints_it(server, repo, monkeypatch, capsys):  # 033 AC18
    server.replies = [reply(PROJECT), saved("# Stack\n- Python 3.12")]
    monkeypatch.chdir(repo)
    fctl(monkeypatch, "context")
    assert requests(server) == [lookup(repo), ("GET", "/api/projects/3/context", None)]
    assert capsys.readouterr().out == "# Stack\n- Python 3.12"


def test_context_empty(server, repo, monkeypatch, capsys):  # 033 AC19
    server.replies = [reply(PROJECT), saved("")]
    monkeypatch.chdir(repo)
    fctl(monkeypatch, "context")
    assert capsys.readouterr() == ("", "")


def test_context_set(server, repo, monkeypatch, capsys):  # 033 AC20
    text = "# Stack\n- Python 3.12 — uv\n\n"
    server.replies = [reply(PROJECT), saved(text)]
    monkeypatch.chdir(repo)
    fctl(monkeypatch, "context", "set", stdin=text)
    assert requests(server) == [lookup(repo), ("PUT", "/api/projects/3/context", {"context_md": text})]
    assert server.requests[1][2]["X-Requested-By"] == "fctl"
    assert capsys.readouterr().out == f"Context saved on api ({len(text.encode())} bytes)\n"


@pytest.mark.parametrize("stdin", ["  \n", Terminal()])
def test_context_set_blank(server, repo, monkeypatch, capsys, stdin):  # 033 AC21
    monkeypatch.chdir(repo)
    with pytest.raises(SystemExit) as e:
        fctl(monkeypatch, "context", "set", stdin=stdin)
    assert e.value.code == 1
    assert capsys.readouterr().err == "fctl: context is empty; pass it on stdin\n"
    assert server.requests == []


def test_context_set_too_large(server, repo, monkeypatch, capsys):  # 033 AC22
    server.replies = [reply(PROJECT), reply({"detail": "context over 16 KB"}, 413)]
    monkeypatch.chdir(repo)
    with pytest.raises(SystemExit) as e:
        fctl(monkeypatch, "context", "set", stdin="x" * 16385)
    assert e.value.code == 1
    assert capsys.readouterr().err == "fctl: 413 context over 16 KB\n"


# --- fctl import-factory (031) ---------------------------------------------------------


def imported(*jobs, skipped=0):
    return reply({"imported": [dict(zip(("job", "task_id", "created", "rounds", "transcripts"), j)) for j in jobs],
                  "skipped": skipped})


def test_import_factory(server, repo, monkeypatch, capsys):  # 031 AC38
    server.replies = [reply(PROJECT), imported(("001-a", 12, True, 2, 3), ("002-b", 13, False, 1, 1),
                                               ("003-c", 14, True, 0, 0))]
    monkeypatch.chdir(repo)
    fctl(monkeypatch, "import-factory")
    assert requests(server) == [lookup(repo), ("POST", "/api/projects/3/import-factory", {})]
    assert server.requests[1][2]["X-Requested-By"] == "fctl"
    assert capsys.readouterr().out == (
        "Imported 001-a → #12 (new, 2 rounds, 3 transcripts)\n"
        "Imported 002-b → #13 (updated, 1 round, 1 transcript)\n"
        "Imported 003-c → #14 (new, 0 rounds, 0 transcripts)\n")


@pytest.mark.parametrize("jobs, skipped, out", [
    ([("001-a", 12, True, 0, 0)], 2, "Imported 001-a → #12 (new, 0 rounds, 0 transcripts)\n"
                                     "Skipped 2 lines in factory/backlog.md\n"),
    ([], 1, "Skipped 1 line in factory/backlog.md\n"),
    ([], 0, "No jobs in factory/\n"),
])
def test_import_factory_skipped(server, repo, monkeypatch, capsys, jobs, skipped, out):  # 058 BE31, Q14
    server.replies = [reply(PROJECT), imported(*jobs, skipped=skipped)]
    monkeypatch.chdir(repo)
    fctl(monkeypatch, "import-factory")
    assert capsys.readouterr().out == out


def test_import_factory_one_job(server, repo, monkeypatch, capsys):  # 031 AC39
    server.replies = [reply(PROJECT), imported(("001-a", 12, False, 1, 0))]
    monkeypatch.chdir(repo)
    fctl(monkeypatch, "import-factory", "--job", "001-a")
    assert requests(server)[1] == ("POST", "/api/projects/3/import-factory", {"job": "001-a"})


def test_import_factory_errors(server, repo, monkeypatch, capsys):  # 031 AC40
    server.replies = [reply(PROJECT), reply({"detail": "no job nope in factory/board.json"}, 404)]
    monkeypatch.chdir(repo)
    with pytest.raises(SystemExit) as e:
        fctl(monkeypatch, "import-factory", "--job", "nope")
    assert e.value.code == 1
    assert capsys.readouterr().err == "fctl: 404 no job nope in factory/board.json\n"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{s.getsockname()[1]}"  # bound then closed: nothing listens there
    monkeypatch.setenv("FCTL_URL", url)
    with pytest.raises(SystemExit) as e:
        fctl(monkeypatch, "import-factory")
    assert e.value.code == 1
    assert capsys.readouterr().err == f'fctl: can\'t reach {url} — is "fctl serve" running?\n'
