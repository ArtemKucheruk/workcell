"""docs/data-model-and-api.md §6.1: connect a project, find one by path, patch (move, rename, test command, 108's
GitHub label) or delete one, get or put its context, and sync its GitHub issues (108)."""

import os

from fastapi import APIRouter, HTTPException, Request, Response

from ..dto.github_issues import IssuesSynced, PlaneSyncBody, PlaneSynced
from ..dto.projects import ConnectBody, ConnectOut, ContextBody, ContextOut, ProjectOut, ProjectPatch, ProjectPatched
from ..handlers import github_issues
from ..handlers import plane as plane_handler
from ..handlers import projects as handler
from ..server.deps import ContextItems, GitAdapter, PlaneAdapter, Projects, Runs, Tasks, Workspaces, transaction
from .rounds import NOSNIFF

router = APIRouter()


@router.post("/api/projects/connect")
def connect_project(body: ConnectBody, request: Request, workspaces: Workspaces, projects: Projects,
                    items: ContextItems, tasks: Tasks) -> ConnectOut:
    workspace, name, branch = body.workspace.strip(), body.name.strip(), body.default_branch
    if not os.path.isabs(body.path):
        raise HTTPException(422, "path must be absolute")
    if not workspace:
        raise HTTPException(422, "workspace must not be blank")
    if not name:
        raise HTTPException(422, "name must not be blank")
    if not branch or branch.startswith("-"):  # it becomes a git argument
        raise HTTPException(422, "default_branch must be non-empty and not start with '-'")
    body = body.model_copy(update={"workspace": workspace, "name": name})
    return handler.connect(workspaces, projects, items, tasks, body, str(request.base_url))


@router.get("/api/projects")
def find_project(path: str, projects: Projects, git: GitAdapter) -> ProjectOut:
    return handler.find_project(projects, git, path)


@router.patch("/api/projects/{project_id}")
def patch_project(project_id: int, body: ProjectPatch, workspaces: Workspaces, projects: Projects,
                  tasks: Tasks, runs: Runs, git: GitAdapter) -> ProjectPatched:
    return handler.patch_project(workspaces, projects, tasks, runs, git, project_id, body)


@router.delete("/api/projects/{project_id}", status_code=204)
def delete_project(project_id: int, projects: Projects, tasks: Tasks, runs: Runs) -> None:
    handler.delete_project(projects, tasks, runs, project_id)


@router.post("/api/projects/{project_id}/github-issues/sync")
def sync_github_issues(project_id: int, git: GitAdapter) -> IssuesSynced:
    """108 Q1: the handler opens its own transactions, so no write lock is held while gh runs (AC19)."""
    return github_issues.sync(transaction, git, project_id)


@router.post("/api/projects/{project_id}/plane/sync")
def sync_plane(project_id: int, plane: PlaneAdapter, body: PlaneSyncBody | None = None) -> PlaneSynced:
    """109 AC11: the handler opens its own transactions, so no write lock is held while Plane answers. 128: the
    board's `{"auto": true}` is throttled to one pull per project per 30 s; Q5: no body or `{}` always pulls."""
    return plane_handler.sync(transaction, plane, project_id, auto=bool(body and body.auto))


@router.get("/api/projects/{project_id}/audit")
def audit(project_id: int, projects: Projects, tasks: Tasks, days: str | None = None) -> Response:
    """144 Q1: `days` as a plain string, so every bad value gets the handler's one 422."""
    name, body = handler.audit(projects, tasks, project_id, days)
    return Response(body, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', **NOSNIFF})


@router.get("/api/projects/{project_id}/context")
def get_context(project_id: int, projects: Projects) -> ContextOut:
    return handler.get_context(projects, project_id)


@router.put("/api/projects/{project_id}/context")
def put_context(project_id: int, body: ContextBody, projects: Projects) -> ContextOut:
    return handler.put_context(projects, project_id, body.context_md)
