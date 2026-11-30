"""121: fctl workflow list / templates / show / add / set / delete against a fake server with the API's documented
replies (Q7); the round-trip (AC16) uses the real app."""

import json
import os
import sys
import urllib.parse
from pathlib import Path

import pytest
from controllers.test_projects import H, connect

from workcell.cli.main import main

from ..conftest import PROJECT, Terminal, fctl, reply, requests

GRAPH = {"nodes": [{"id": "start", "type": "start"}], "edges": []}
NIGHTLY = {"id": 7, "project_id": 3, "name": "Nightly", "kind": "workflow", "graph": GRAPH,
           "created_at": "2026-10-21T08:00:00Z", "updated_at": "2026-10-21T09:30:00Z"}
ITEM = {"id": 7, "name": "default", "kind": "workflow", "nodes": 10, "created_at": "2026-10-21T08:00:00Z",
        "updated_at": "2026-10-21T09:30:00Z"}
GONE = (204, "application/json", b"")
NOT_FOUND = reply({"detail": "Factory #99 not found"}, 404)
PROMPT = ("Delete workflow #7 Nightly?\nThis removes the factory's design from the app. Files in the repo, such as the"
          " ones Create factory wrote, stay.\nAn automation's schedule goes with it; its runs stay in the app.\n"
          "Delete? [y/N] ")


def run(monkeypatch, capsys, *argv, stdin="", code=0):
    """fctl with argv; returns (stdout, stderr) after asserting the exit code."""
    if code:
        with pytest.raises(SystemExit) as e:
            fctl(monkeypatch, *argv, stdin=stdin)
        assert e.value.code == code
    else:
        fctl(monkeypatch, *argv, stdin=stdin)
    return capsys.readouterr()


def lookup(repo) -> tuple:
    return ("GET", "/api/projects?" + urllib.parse.urlencode({"path": os.path.realpath(repo)}), None)


# --- AC1, AC2: the group, and the project lookup -------------------------------------------------------------------


def test_group_needs_a_sub_command(server, monkeypatch, capsys):  # AC1
    _, err = run(monkeypatch, capsys, "workflow", code=2)
    assert err.startswith("usage: fctl workflow")
    assert server.requests == []


def test_outside_a_repo(server, tmp_path, monkeypatch, capsys):  # AC2
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.chdir(nowhere)
    for argv in (["list"], ["add", "Nightly"]):
        _, err = run(monkeypatch, capsys, "workflow", *argv, code=1)
        assert err == f"fctl: not inside a git repository: {os.getcwd()}\n"
    assert server.requests == []


def test_unconnected_repo(server, repo, monkeypatch, capsys):  # AC2
    monkeypatch.chdir(repo)
    detail = f"no project at {os.path.realpath(repo)}"
    server.reply = reply({"detail": detail}, 404)
    _, err = run(monkeypatch, capsys, "workflow", "list", code=1)
    assert err == f"fctl: 404 {detail}\n"
    assert requests(server) == [lookup(repo)]


def test_from_a_worktree(server, repo, monkeypatch, capsys):  # AC2: the main checkout's project
    from conftest import git
    worktree = repo / ".claude" / "worktrees" / "x"
    git(repo, "worktree", "add", "-q", "-b", "factory/x", str(worktree))
    monkeypatch.chdir(worktree)
    server.replies = [reply(PROJECT), reply([])]
    run(monkeypatch, capsys, "workflow", "list")
    assert requests(server)[0] == lookup(repo)


# --- list, templates ---------------------------------------------------------------------------------------------


def test_list(server, repo, monkeypatch, capsys):  # AC3
    monkeypatch.chdir(repo)
    server.replies = [reply(PROJECT), reply([ITEM, ITEM | {"id": 9, "name": "audit", "kind": "automation", "nodes": 1}])]
    out, err = run(monkeypatch, capsys, "workflow", "list")
    assert requests(server) == [lookup(repo), ("GET", "/api/projects/3/factories", None)]
    assert (out, err) == ("#7 workflow default · 10 nodes · updated 2026-10-21T09:30:00Z\n"
                          "#9 automation audit · 1 node · updated 2026-10-21T09:30:00Z\n", "")


def test_list_empty(server, repo, monkeypatch, capsys):  # AC4
    monkeypatch.chdir(repo)
    server.replies = [reply(PROJECT), reply([])]
    out, _ = run(monkeypatch, capsys, "workflow", "list")
    assert out == "No workflows or automations in api\n"


def test_templates(server, tmp_path, monkeypatch, capsys):  # AC2, AC5: no repo, no lookup
    monkeypatch.chdir(tmp_path)
    server.reply = reply([{"key": "standard", "name": "Standard", "description": "Spec, build, review", "kind": "workflow"},
                          {"key": "security-audit", "name": "Security audit", "description": "Audit", "kind": "automation"}])
    out, _ = run(monkeypatch, capsys, "workflow", "templates")
    assert requests(server) == [("GET", "/api/factory-templates", None)]
    assert out == "standard (workflow) Standard: Spec, build, review\nsecurity-audit (automation) Security audit: Audit\n"


# --- show ---------------------------------------------------------------------------------------------------------


def test_show(server, tmp_path, monkeypatch, capsys):  # AC6
    monkeypatch.chdir(tmp_path)
    server.reply = reply(NIGHTLY | {"name": "Ночной"})
    out, _ = run(monkeypatch, capsys, "workflow", "show", "7")
    assert requests(server) == [("GET", "/api/factories/7", None)]
    assert out == json.dumps(NIGHTLY | {"name": "Ночной"}, indent=2, ensure_ascii=False) + "\n"
    assert "Ночной" in out


def test_show_unknown(server, monkeypatch, capsys):  # AC7
    server.reply = NOT_FOUND
    assert run(monkeypatch, capsys, "workflow", "show", "99", code=1) == ("", "fctl: 404 Factory #99 not found\n")


# --- add ----------------------------------------------------------------------------------------------------------


def test_add(server, repo, monkeypatch, capsys):  # AC8
    monkeypatch.chdir(repo)
    server.replies = [reply(PROJECT), reply(NIGHTLY | {"id": 9}, 201)]
    out, _ = run(monkeypatch, capsys, "workflow", "add", "Nightly")
    assert requests(server) == [lookup(repo), ("POST", "/api/projects/3/factories", {"name": "Nightly"})]
    assert server.requests[1][2]["X-Requested-By"] == "fctl"
    assert out == f"Added workflow #9 Nightly to api → {os.environ['FCTL_URL']}/projects/3/factories/9\n"


def test_add_kind_and_template(server, repo, monkeypatch, capsys):  # AC8
    monkeypatch.chdir(repo)
    server.replies = [reply(PROJECT), reply(NIGHTLY | {"id": 9, "kind": "automation"}, 201)]
    out, _ = run(monkeypatch, capsys, "workflow", "add", "Nightly", "--kind", "automation", "--template", "bug-fix")
    assert requests(server)[1][2] == {"name": "Nightly", "kind": "automation", "template": "bug-fix"}
    assert out.startswith("Added automation #9 Nightly to api → ")


def test_add_bad_kind(server, repo, monkeypatch, capsys):  # AC9
    monkeypatch.chdir(repo)
    _, err = run(monkeypatch, capsys, "workflow", "add", "Nightly", "--kind", "job", code=2)
    assert err.startswith("usage: fctl workflow add") and "invalid choice: 'job'" in err
    assert server.requests == []


@pytest.mark.parametrize("status, detail", [
    (409, "factory Nightly already exists"),
    (422, "name must not be blank"),
    (422, "unknown template nightly: use standard, bug-fix, security-audit, ml-experiment, or test-coverage"),
])
def test_add_refused(server, repo, monkeypatch, capsys, status, detail):  # AC10
    monkeypatch.chdir(repo)
    server.replies = [reply(PROJECT), reply({"detail": detail}, status)]
    assert run(monkeypatch, capsys, "workflow", "add", "Nightly", code=1) == ("", f"fctl: {status} {detail}\n")


# --- set ----------------------------------------------------------------------------------------------------------


def test_set_name(server, tmp_path, monkeypatch, capsys):  # AC11
    monkeypatch.chdir(tmp_path)
    server.reply = reply(NIGHTLY | {"graph": {"nodes": [{"id": str(i)} for i in range(10)], "edges": []}})
    out, _ = run(monkeypatch, capsys, "workflow", "set", "7", "--name", "Nightly", stdin=Terminal())
    assert requests(server) == [("PUT", "/api/factories/7", {"name": "Nightly"})]
    assert out == "Saved #7 Nightly (workflow, 10 nodes)\n"


@pytest.mark.parametrize("stdin", [json.dumps(GRAPH), json.dumps(NIGHTLY)])  # a bare graph, or a whole show output
def test_set_graph(server, monkeypatch, capsys, stdin):  # AC12
    server.reply = reply(NIGHTLY)
    out, _ = run(monkeypatch, capsys, "workflow", "set", "7", "--graph", "-", stdin=stdin)
    assert requests(server) == [("PUT", "/api/factories/7", {"graph": GRAPH})]
    assert out == "Saved #7 Nightly (workflow, 1 node)\n"


def test_set_name_and_graph(server, monkeypatch, capsys):  # AC12: one PUT
    server.reply = reply(NIGHTLY)
    run(monkeypatch, capsys, "workflow", "set", "7", "--name", "Nightly", "--graph", "-", stdin=json.dumps(GRAPH))
    assert requests(server) == [("PUT", "/api/factories/7", {"name": "Nightly", "graph": GRAPH})]


def test_set_nothing(server, monkeypatch, capsys):  # AC13
    _, err = run(monkeypatch, capsys, "workflow", "set", "7", code=2)
    assert err.startswith("usage: fctl workflow set") and "pass --name, --graph -, or both" in err
    assert server.requests == []


def test_set_graph_not_dash(server, monkeypatch, capsys):  # AC14
    _, err = run(monkeypatch, capsys, "workflow", "set", "7", "--graph", "g.json", code=2)
    assert err.startswith("usage: fctl workflow set")
    assert server.requests == []


@pytest.mark.parametrize("stdin, message", [
    ("", "graph is empty; pipe the JSON on stdin with --graph -"),
    ("  \n", "graph is empty; pipe the JSON on stdin with --graph -"),
    (Terminal(), "graph is empty; pipe the JSON on stdin with --graph -"),
    ("{nodes", "graph is not a JSON object: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)"),
    ("[1, 2]", "graph is not a JSON object: got list"),
])
def test_set_bad_stdin(server, monkeypatch, capsys, stdin, message):  # AC14
    assert run(monkeypatch, capsys, "workflow", "set", "7", "--graph", "-", stdin=stdin, code=1) == ("", f"fctl: {message}\n")
    assert server.requests == []


@pytest.mark.parametrize("status, detail, printed", [
    (404, "Factory #99 not found", "Factory #99 not found"),
    (409, "factory default already exists", "factory default already exists"),
    (422, "graph needs exactly one start node, not 0", "graph needs exactly one start node, not 0"),
    (422, [{"loc": ["body", "graph", "nodes"], "msg": "Field required"}],
     '[{"loc": ["body", "graph", "nodes"], "msg": "Field required"}]'),
])
def test_set_refused(server, monkeypatch, capsys, status, detail, printed):  # AC15
    server.reply = reply({"detail": detail}, status)
    out, err = run(monkeypatch, capsys, "workflow", "set", "99", "--graph", "-", stdin=json.dumps(GRAPH), code=1)
    assert (out, err) == ("", f"fctl: {status} {printed}\n")


def test_show_set_round_trip(server, client, monkeypatch, capsys):  # AC16
    project = connect(client)["id"]
    made = client.post(f"/api/projects/{project}/factories", json={"name": "default"}, headers=H)
    assert made.status_code == 201, made.text
    factory = client.get(f"/api/factories/{made.json()['id']}").json()
    server.reply = reply(factory)
    shown, _ = run(monkeypatch, capsys, "workflow", "show", str(factory["id"]))
    run(monkeypatch, capsys, "workflow", "set", str(factory["id"]), "--graph", "-", stdin=shown)
    method, path, body = requests(server)[1]
    assert (method, path) == ("PUT", f"/api/factories/{factory['id']}")
    assert body == {"graph": factory["graph"]}
    assert client.put(path, json=body, headers=H).status_code == 200
    assert client.get(path).json()["graph"] == factory["graph"]


# --- delete -------------------------------------------------------------------------------------------------------


def test_delete_yes(server, tmp_path, monkeypatch, capsys):  # AC17
    monkeypatch.chdir(tmp_path)
    server.replies = [reply(NIGHTLY), GONE]
    out, err = run(monkeypatch, capsys, "workflow", "delete", "7", "--yes", stdin="y\n")
    assert requests(server) == [("GET", "/api/factories/7", None), ("DELETE", "/api/factories/7", None)]
    assert (out, err) == ("Deleted workflow #7 Nightly\n", "")
    assert sys.stdin.read() == "y\n"


def test_delete_not_a_terminal(server, monkeypatch, capsys):  # AC18
    out, err = run(monkeypatch, capsys, "workflow", "delete", "7", stdin="y\n", code=1)
    assert (out, err) == ("", "fctl: not a terminal; pass --yes to delete #7 without asking\n")
    assert server.requests == []


@pytest.mark.parametrize("answer", ["y\n", " YES \n"])
def test_delete_confirmed(server, monkeypatch, capsys, answer):  # AC18
    server.replies = [reply(NIGHTLY), GONE]
    out, _ = run(monkeypatch, capsys, "workflow", "delete", "7", stdin=Terminal(answer))
    assert out == PROMPT + "Deleted workflow #7 Nightly\n"
    assert [m for m, _, _ in requests(server)] == ["GET", "DELETE"]


@pytest.mark.parametrize("answer", ["n\n", "", "yep\n"])  # "" is EOF
def test_delete_declined(server, monkeypatch, capsys, answer):  # AC18
    server.replies = [reply(NIGHTLY)]
    assert run(monkeypatch, capsys, "workflow", "delete", "7", stdin=Terminal(answer), code=1) == (
        PROMPT, "fctl: not deleted\n")
    assert [m for m, _, _ in requests(server)] == ["GET"]


def test_delete_unknown(server, monkeypatch, capsys):  # AC19
    server.reply = NOT_FOUND
    assert run(monkeypatch, capsys, "workflow", "delete", "99", "--yes", code=1) == (
        "", "fctl: 404 Factory #99 not found\n")
    assert requests(server) == [("GET", "/api/factories/99", None)]


# --- AC20, AC23: the skill, and factory runs don't get it ---------------------------------------------------------


def test_setup_writes_the_workflow_skill(server):  # AC20
    main(["setup"])
    text = (Path(os.environ["HOME"]) / ".claude" / "skills" / "fctl" / "SKILL.md").read_text()
    front, body = text[4:].split("\n---\n", 1)
    assert "workflows and automations" in front
    rule1 = body[body.index("1. "):body.index("2. ")]
    assert "fctl workflow" in rule1
    recipe = body[body.index("### Workflows and automations"):]
    recipe = recipe[:recipe.index("\n### ")]
    for text in ("fctl workflow list", "fctl workflow templates", "fctl workflow show", ".fctl/graph.json",
                 "fctl workflow set", "--graph - < .fctl/graph.json", "fctl workflow add", "--name",
                 "fctl workflow delete", "explicit"):
        assert text in recipe, text


def test_runs_dont_get_workflow():  # AC23
    from workcell.handlers.runs import ALLOWED_TOOLS
    assert not any("workflow" in rule for rule in ALLOWED_TOOLS)
    skill = (Path(__file__).resolve().parents[3] / "src" / "workcell" / "global_skills" / "fctl" / "SKILL.md").read_text()
    agent = skill[skill.index("## If you are an agent inside a factory run"):]
    assert "workflow" not in agent
