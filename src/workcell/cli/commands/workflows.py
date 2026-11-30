"""121: `fctl workflow <sub>`, the factories API (docs/data-model-and-api.md §6, factories) for a Claude Code session.
`list` and `add` need the repo (AC2); factory ids are global, so the rest work from any directory."""

import json
import sys

from ..client import api, base_url
from ..git import main_checkout
from ..output import fail, stdin_text
from .projects import plural, project_at

# 121 AC18: the Workflows page's delete sentence (FactoriesPage.jsx DELETE_TEXT), word for word; Q6: plus what
# docs/data-model-and-api.md §5 says an automation's delete does
REMOVES = ("This removes the factory's design from the app. Files in the repo, such as the ones Create factory wrote,"
           " stay.")
AUTOMATION = "An automation's schedule goes with it; its runs stay in the app."


def workflow_list(args):
    """AC3, AC4: one line per factory, in the API's order (by name, then id)."""
    project = project_at(main_checkout())
    factories = api("GET", f"/api/projects/{project['id']}/factories")
    if not factories:
        print(f"No workflows or automations in {project['name']}")
    for f in factories:
        print(f"#{f['id']} {f['kind']} {f['name']} · {plural(f['nodes'], 'node')} · updated {f['updated_at']}")


def workflow_templates(args):
    """AC5"""
    for t in api("GET", "/api/factory-templates"):
        print(f"{t['key']} ({t['kind']}) {t['name']}: {t['description']}")


def workflow_show(args):
    """AC6, Q2: the whole <Factory>, so `set --graph -` can take it back as it is (AC12)."""
    print(json.dumps(api("GET", f"/api/factories/{args.id}"), indent=2, ensure_ascii=False))


def workflow_add(args):
    """AC8: only the keys given, so the API's defaults (workflow, standard) stand."""
    body = {"name": args.name}
    if args.kind is not None:
        body["kind"] = args.kind
    if args.template is not None:
        body["template"] = args.template
    project = project_at(main_checkout())
    f = api("POST", f"/api/projects/{project['id']}/factories", body)
    print(f"Added {f['kind']} #{f['id']} {f['name']} to {project['name']}"
          f" → {base_url()}/projects/{project['id']}/factories/{f['id']}")


def read_graph() -> dict:
    """AC12, AC14: stdin's JSON object; a whole `show` output gives its `graph`. Refused before any request."""
    text = stdin_text()
    if not text.strip():
        fail("graph is empty; pipe the JSON on stdin with --graph -")
    try:
        obj = json.loads(text)
    except ValueError as e:
        fail(f"graph is not a JSON object: {e}")
    if not isinstance(obj, dict):
        fail(f"graph is not a JSON object: got {type(obj).__name__}")
    return obj["graph"] if "graph" in obj else obj


def workflow_set(args):
    """AC11–AC13, Q4: PUT with only the keys given; neither is a local usage error."""
    if args.name is None and args.graph is None:
        args.usage_error("pass --name, --graph -, or both")
    body = {}
    if args.name is not None:
        body["name"] = args.name
    if args.graph is not None:
        body["graph"] = read_graph()
    f = api("PUT", f"/api/factories/{args.id}", body)
    print(f"Saved #{f['id']} {f['name']} ({f['kind']}, {plural(len(f['graph']['nodes']), 'node')})")


def workflow_delete(args):
    """AC17–AC19, Q5: like fctl task delete. The GET names it, and its 404 stops before any DELETE."""
    if not args.yes and not sys.stdin.isatty():
        fail(f"not a terminal; pass --yes to delete #{args.id} without asking")
    f = api("GET", f"/api/factories/{args.id}")
    name = f"{f['kind']} #{f['id']} {f['name']}"
    if not args.yes:
        print(f"Delete {name}?")
        print(REMOVES)
        print(AUTOMATION)
        try:
            answer = input("Delete? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            fail("not deleted")
    api("DELETE", f"/api/factories/{args.id}")
    print(f"Deleted {name}")
