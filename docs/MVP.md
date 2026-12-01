# Workcell — MVP design

Status: draft · Working name: Workcell · CLI name: `fctl`

Built on the loop of the file-based bootstrap factory that built this app's first jobs (now
retired). The loop, the agents, and the rules stay the same except where this document lists a
change (see §4.3).

| File | Sections |
|---|---|
| `MVP.md` (this file) | 1 Overview · 2 Concepts · 3 User flows · 4 Architecture · 9 Scope vs Later · 10 Open questions |
| [`data-model-and-api.md`](data-model-and-api.md) | 5 Data model · 6 API |
| [`claude-code.md`](claude-code.md) | 7 Claude Code integration (commands, templates, submit example, status updates) |
| [`ui.md`](ui.md) | 8 UI (screens, board and review wireframes) |

---

## 1. Overview

### Problem
The file-based factory works, but all of its state sits in `board.json` and markdown
files inside each repo. Every repo has its own dashboard. Reviewing means reading markdown
files and running `git diff` in a terminal, and the factory merges to main on its own.
With several projects there is no single place that shows what is queued, what is running,
and what is waiting on me.

### Goals
- One local app tracks the features I want to ship, per project, with projects grouped
  into workspaces.
- The app runs the factory loop. A **Run** button spawns headless Claude Code, and the
  app's API and database are the only place factory state lives.
- Every change gets a GitHub-style review in the app. Agents never commit. I commit and
  merge, either by hand or with the **Create PR** and **Merge PR** buttons (§3.7).
- Installing the factory into a repo takes one click.
- Runs use my Claude Pro subscription through my claude.ai login. They never bill per token
  through the API.

### Non-goals (MVP)
- Multiple users, auth, cloud hosting.
- Agents committing, pushing, merging, or opening GitHub PRs. Only my click on Create PR or
  Merge PR runs git or `gh` writes.
- Any GitHub API integration beyond those two buttons and project Settings' **Sync now** (108), a read
  (`gh issue list`) that brings the repo's open issues into Backlog. All three go through my `gh` login, and
  only on my click: no periodic sync, no webhooks, no other `gh` write.
- Editing code in the browser.

---

## 2. Concepts & glossary

| Term | Meaning |
|---|---|
| **Workspace** | A named group of projects, e.g. `work` or `personal`. |
| **Project** | One local git repo, identified by its main checkout path. It is registered by running `/factory-connect` inside the repo. |
| **Task** | One feature or fix in a project. Its **status** is the kanban column: `backlog → in_progress → review → done`. |
| **Stage** | The factory sub-step inside a status: `spec`, `build`, `agent_review`, `approval`, `rework` (all in_progress), and `human_review`, `escalated` (both review). See §5.2. |
| **Run** | One headless `claude -p "/factory <id>"` process that the app spawns to move a task forward. A task has at most one active run; across all projects, at most `max_concurrent_runs` (default 2, set on Settings) run at once (§4.4). |
| **Round** | One builder submission plus the four reviewer verdicts on it. A submission is a diff snapshot plus build notes. Rounds are numbered 1, 2, 3… per task and never reset. Each snapshot is the full diff against the base, not an increment. |
| **Review** | The app's "PR": the review page of a task. It shows every round, the latest snapshot's files and diff with +/− counts, the agent verdicts, the inline comments, the approver's decision, and mine. |
| **Verdict** | A reviewer agent's `PASS` or `CHANGES` on a round, plus a markdown body. |
| **Decision** | The approver's `APPROVE`/`ESCALATE`, or my own `APPROVE`/`CHANGES_REQUESTED`. |
| **Factory** | The `/factory` orchestrator skill plus 7 subagents, which Create factory writes into `<repo>/.claude/` from the app's templates. A project can also hold named factory designs: graphs of agents and conditions edited on a canvas and saved in the app (§3.2). |
| **Agent** | One subagent file: `spec-writer`, `builder`, `review-security`, `review-ux`, `review-ui`, `review-code`, `approver`. |
| **Worktree** | A git worktree at `<repo>/.claude/worktrees/<id>-<slug>` on branch `factory/<id>-<slug>`, made with worktrunk (`wt`). Before every run it gets the main checkout's gitignored files (`.env`, `node_modules`, caches), never `.venv/` (§4.4). The builder edits only this directory. |
| **fctl** | The app's CLI. Agents use it to talk to the API, and I use it to start the server. |

---

## 3. User flows

### 3.0 One-time install
The app runs in Docker (§4.6). compose.yaml publishes `127.0.0.1:4545` and `127.0.0.1:3000`
itself; the override is optional, and needed before connecting a project (mounts, uid:gid). In the repo:
```
cp compose.override.example.yaml compose.override.yaml   # optional: project roots, uid:gid, ports
docker compose up --build                                 # the app, from now on
docker compose exec backend claude auth login             # once, in a second terminal
```
The app opens at `http://127.0.0.1:3000`. `fctl` also goes on the host:
```
uv tool install ~/personalProjects/workcell   # puts `fctl` on PATH
fctl setup     # writes ~/.claude/skills/factory-connect, factory-submit, and fctl
```
The `/factory-connect` and `/factory-submit` skills run `fctl` on the host against the
backend on `127.0.0.1:4545`.

With Docker, `docker compose up -d` keeps it in the background and `docker compose restart` picks
up new code.

Without Docker, the one-time install is `fctl service install` (098), after
`uv tool install --editable <checkout>`: the backend (127.0.0.1:4545, data in
`~/.workcell/`) and the frontend server (127.0.0.1:3000) become launchd agents (macOS) or
`systemd --user` units (Linux) that start at login and restart on a crash. After a merge,
`fctl service reload` rebuilds the frontend and restarts both; `fctl service status` and
`fctl service logs` show them. In the foreground instead, run `fctl serve` plus the frontend server:
`npm --prefix frontend ci && npm --prefix frontend run build && node frontend/server.js`. Tests and
the factory's reviewers run it this way.

### 3.1 Connect a project
1. In the repo, in my Claude Code session: `/factory-connect personal`
2. Claude inspects the repo to find the test command, then runs:
   `fctl connect --workspace personal --test-cmd "pytest -q"`
3. `fctl` collects the path (`git rev-parse --show-toplevel`), the name (directory name),
   the remote (`git remote get-url origin`), and the default branch (`origin/HEAD`, falling
   back to the current branch). It sends `POST /api/projects/connect`.
4. The output is `Connected api-server (personal) → http://127.0.0.1:4545/projects/3`.
   Running it again updates the project. An unknown workspace is created on the spot.

### 3.2 Create a factory
1. Project **Settings** (`/projects/{id}/settings`) → **Create factory**.
2. The app renders its templates with the project's name, test command, and default branch,
   and writes 8 files: `.claude/skills/factory/SKILL.md` and `.claude/agents/*.md`.
   Existing files are skipped and listed, unless I tick *Overwrite*.
3. The page shows the files it wrote and the command to commit them:
   `git add .claude/skills/factory .claude/agents && git commit -m "Add factory"`
4. **Run** stays disabled, with that same hint, until the factory is `ready`. Worktrees are created
   from `main`, so the factory has to be committed there before a run can see it. The app reads
   one of four factory states with one `git cat-file blob main:.claude/skills/factory/SKILL.md`,
   in this order:
   - `ready`: SKILL.md is a committed file on `main` containing the bytes `fctl stage`. The app's
     template always calls `fctl stage`, so a committed Create factory reads `ready`.
   - `legacy`: SKILL.md is committed on `main` but lacks `fctl stage`. This is the file-based
     bootstrap loop (this repo's own `/factory`): it keeps its state in `factory/` and reads
     `/factory <id>` as a new feature, so a run would start the wrong job.
   - `uncommitted`: SKILL.md isn't committed on `main` (or git fails, or it isn't a file there),
     but it is on disk.
   - `none`: neither.

   Every run (Run, Retry, Run next, and Request changes' rework run) refuses a `legacy` repo with
   `this repo runs the file-based /factory loop: Create factory with Overwrite, then commit it on main`,
   and the board and task pages show it as the hint. To fix it, Create factory with *Overwrite*,
   then commit the files on `main`. Until that commit the state stays `legacy`: the committed file
   decides, not the one on disk. Meanwhile the board's automatic `factory/` sync
   (`docs/data-model-and-api.md §6.1` import-factory) keeps showing the bootstrap's jobs.

Design a factory: Project → **Workflows** → **+ New workflow** or **+ New automation** (a name and a template) →
the designer opens on the template's graph → drag or click agents and conditions from the palette, connect handles, and edit the
selected node in the side panel → **Save** or Ctrl/⌘+S. Save shows a refusal (a bad graph,
`docs/data-model-and-api.md §6.1`) beside it, and the design stays unsaved. → **Files** shows the
last saved design compiled into Claude Code files (`docs/claude-code.md §7.3`):
`.claude/skills/<factory-slug>/SKILL.md` and one `.claude/agents/<name>.md` per agent node. A graph
the compile refuses shows its detail instead. **Download .zip** saves them, and **Write to repo**
writes them with step 2's writer: existing files skipped unless *Overwrite*, the same written and
skipped lists, and a commit hint naming `.claude/skills/<factory-slug>`. A design reaches
`.claude/` only through Write to repo, and runs use `.claude/skills/factory/`: only a factory
whose name slugs to `factory` writes the skill runs start, and step 4 is unchanged.

A design's kind is fixed when it is created (101): a **workflow** is the factory loop, run on board tasks; an
**automation** runs on the repo itself, with no task (Security audit, Test coverage). The Workflows page lists
each kind in its own section with its own **+ New**: + New automation offers the templates built for repo runs
(Security audit, Test coverage), + New workflow the rest, Standard checked. The designer is the same for both and
shows the kind beside the name. An automation runs by hand with **Run now** on its row (102, §4.4), or on a
schedule set on the project's Scheduler page (104, §4.3).

The templates (088; graphs in `docs/data-model-and-api.md §6.1`, agents in `docs/claude-code.md §7.3`):
- **Standard** (the default): the default loop. Spec, build, then security, UX, UI, and code reviews; up to 2
  rounds; the approver decides.
- **Bug fix**: reproduce the bug as a failing test, fix its root cause, then code and security reviews.
- **Security audit**: audit dependencies, secrets, and code; write `SECURITY-AUDIT.md` and fix what is safe;
  security review. Built for scheduled runs: give it a schedule on the Scheduler page.
- **ML experiment**: check the data and baseline, run the experiment, and gate it on eval metrics against the
  baseline.
- **Test coverage**: find risky untested code and pin its behavior with tests, leaving production code unchanged.

### 3.3 Add a feature
Board → **+ New task** → title and description (markdown) → the card lands at the bottom of
Backlog as `#12`. CLI alternative: `fctl task add "Rate-limit login endpoint"`.
I can reorder Backlog by dragging. **Run next** always takes the top card.

### 3.4 Run the factory
I click **Run** on #12, or **Run next**. What follows:

| # | Who | What happens | Status · stage |
|---|---|---|---|
| 1 | app | Creates the worktree `.claude/worktrees/12-rate-limit-login` on `factory/12-rate-limit-login` from `main` with `wt switch`, copies the main checkout's gitignored files into it with `wt step copy-ignored`, then spawns `claude -p "/factory 12"` in it (§4.4) | backlog → **in_progress** · — |
| 2 | orchestrator | `fctl stage 12 spec`, spawns spec-writer → `fctl spec 12` | in_progress · spec |
| 3 | orchestrator | `fctl stage 12 build`, spawns `builder-12` → edits the worktree, runs `pytest -q`, `fctl submit 12` → round 1 | in_progress · build |
| 4 | orchestrator | `fctl stage 12 agent_review`, spawns 4 reviewers in one message → each runs `fctl verdict 12 <reviewer> …`. The chips fill in live. | in_progress · agent_review |
| 5 | orchestrator | WAIT FOR ALL (4/4 verdicts). If any is CHANGES and this run has had fewer than 2 rounds: `fctl stage 12 build`, SendMessage `builder-12` → round 2 → back to step 4 | in_progress · build ↔ agent_review |
| 6 | orchestrator | All PASS, or round cap reached → `fctl stage 12 approval`, spawns approver → `fctl decide 12 APPROVE\|ESCALATE` | in_progress · approval |
| 7 | orchestrator | APPROVE → `fctl stage 12 human_review`. ESCALATE → `fctl stage 12 escalated` (red "needs you"). The orchestrator then stops. | **review** · human_review / escalated |
| 8 | app | The process exits. The app records the exit code on the run. | unchanged |

If a run dies before step 7, the card shows **stalled · build** (for example) with
**Retry**. That includes a run that hit the Pro usage limit: I Retry once the limit resets.
Retry spawns `/factory 12` again, and the orchestrator picks up from the task's current
stage.

### 3.5 Review in the app
I open the card and go to **Review**. The **Conversation** tab shows the description, the
spec summary, each round's verdicts, and the timeline. **Files changed** shows the file tree
with +/− per file and a unified diff. Clicking a line number adds an inline comment, and
reviewer agents' inline comments show up in the same place.

### 3.6 Request changes
1. I add inline comments and a summary, then click **Request changes** (CLI alternative:
   `fctl rework 12 "note"`).
2. The app records my `CHANGES_REQUESTED` decision, sets status · stage to in_progress · rework,
   and spawns `/factory 12` in the same worktree.
3. The orchestrator sees `rework` and spawns a fresh `builder-12`. That builder reads
   `fctl show 12 --feedback`, which has my summary and inline comments, and submits round 3
   (trigger `human`). Agent review and the approver then run as in §3.4 steps 4–7, and the
   task returns to Review.

### 3.7 Approve and commit
Agents never commit. I commit and merge either by hand (step 2) or with the buttons (steps 3–4).
1. **Approve** records my `APPROVE` decision and moves the task to done. Approving runs no git.
2. The review page shows the commands under **Commit it yourself**, for doing it by hand:
   ```
   cd .claude/worktrees/12-rate-limit-login
   git add -A && git commit -m "Rate-limit login endpoint"
   git push -u origin factory/12-rate-limit-login     # then open a PR, or merge locally
   cd ~/code/api-server && wt remove factory/12-rate-limit-login
   ```
3. Or **Create PR** (task and review pages, docs/ui.md §8.2), for a done task whose worktree has
   uncommitted changes or commits beyond the default branch. It runs `git add -A` and
   `git commit -m <task title>` in the worktree under my git identity (hooks and signing apply; no
   attribution), `git push -u origin <branch>` (never forced), then `gh pr create` against the
   default branch, or reuses the branch's open PR. The body holds the description's first
   paragraph, the round count, the latest verdicts, the approver's decision, and the task's app
   URL. The PR's URL is saved on the task, with a `PR #N opened` event. The page then shows the
   PR link, its state, and its checks, polled every 10 s while it is open.
4. **Merge PR** asks in a dialog, then runs `gh pr merge <n> --merge` (a merge commit). Then
   `git fetch origin` in the main checkout and `git merge --ff-only origin/<default>`, but only
   when the checkout is on the default branch, clean (untracked files count), and behind origin;
   otherwise it skips that and says why. Last, `wt remove --foreground --no-delete-branch
   --no-hooks <branch>`, `git branch -d`, and `git push origin --delete <branch>`, none forced; a
   failed step (no `wt` included) is a note, and the rest still run.

Both buttons need `origin` on github.com and `gh` installed and logged in (`gh auth status`).
Every refusal shows git's or gh's own message.

### 3.8 Submit without the factory
Any Claude Code session, in any connected repo: `/factory-submit` creates a task straight in
Review from the current working tree. The full example is in §7.4.

---

## 4. Architecture

### 4.1 Components

```
     Browser                         My Claude Code terminal
        │ fetch JSON (poll 3s)             │ /factory-connect, /factory-submit → fctl
        ▼                                  │
┌─ frontend/server.js (127.0.0.1:3000) ─┐  │
│ built SPA (dist/)    /api/* proxy     │  │
└───────┬───────────────────────────────┘  │
        │ /api/* (HTTP)                    │ (HTTP)
        ▼                                  ▼
┌─────────────────────────── fctl serve  (127.0.0.1:4545, backend) ─────────────────────────┐
│  JSON API   run manager   template writer   git reader (tree, file, worktree)             │
└────┬──────────────▲──────────┬────────────────┬──────────────────────┬────────────────────┘
     │ sqlite3      │ fctl     │ spawn / stop   │ write once           │ git subprocess
     ▼              │ (HTTP)   ▼                ▼                      ▼
 ~/.claude-     ┌───┴──────────────────────────────┐  <repo>/.claude/     <repo> main checkout
 factories/     │ claude -p "/factory 12"          │  skills/factory/     + .claude/worktrees/*
 factory.db     │ cwd = .claude/worktrees/12-…     │  agents/*.md
 runs/*.jsonl ◄─┤ orchestrator → spec-writer,      │
  (stdout log)  │ builder-12, 4 reviewers, approver│── edits files ──► worktree only
                └──────────────────────────────────┘
```

- **Browser → frontend → backend.** The browser loads the SPA from the frontend server. The
  SPA fetches JSON through the frontend's `/api` proxy, which forwards it to `fctl serve`.
  The board, task, and run-log views poll every 3 s.
- **App → Claude Code.** The app spawns a subprocess. stdout (`stream-json`) goes to
  `runs/<run-id>.jsonl`, and on exit the app reads the final `result` event for status,
  and `session_id`.
- **Agents → app.** Agents run `fctl …` through Bash, which makes a JSON HTTP call to
  127.0.0.1. Agents never touch the database or any file outside the worktree.
- **App → DB.** stdlib `sqlite3`, WAL mode. The app is the only process that writes.
- **App → git.** The app shells out to `git` to list files, show files, and check whether the
  factory is committed, and to worktrunk (`wt`) to create task worktrees, copy the main
  checkout's gitignored files into them, and remove them on Merge PR. Every call is an argument
  list with a timeout, in `adapters/git.py`.

### 4.2 Stack
Python 3.12 with FastAPI and uvicorn. Storage is stdlib `sqlite3`, with no ORM and one
`schema.sql` that runs at startup. markdown-it-py renders markdown with raw HTML turned off.
The package is built with uv and has 4 runtime dependencies.

The frontend lives in `frontend/`: a Vite + React SPA in plain JSX, styled with Tailwind v4
and routed with react-router. highlight.js, installed from npm, highlights code. The fonts
come from `@fontsource-variable/ibm-plex-sans` and `@fontsource-variable/jetbrains-mono`, which
Vite bundles into `dist/`: they are self-hosted, so the app on 127.0.0.1 works offline and
calls no CDN. Components come from Preline UI, the free `preline` package (MIT, with Preline's
Fair Use License), installed from npm and bundled into `dist/` the same way, with no Preline
Pro. Tests run on
vitest with @testing-library/react and jsdom. `frontend/server.js` serves the built SPA and
proxies `/api` to the backend. It runs on `node:http` with no extra dependencies. The
frontend needs Node 22 and npm.

Why this stack: the app is mostly subprocess, git, SQLite, and text handling, which is
boring and well supported in Python. FastAPI validates requests and serves `/docs` for free,
which helps when writing agent prompts. SQLite fits one user and one writer process, and it
is one file to back up. The `fctl` CLI ships in the same package but imports only the
stdlib, so agents' calls start fast.

Why this frontend:
- The pages are interactive: drag and drop with inline 409s, the review page's round
  selector, deep-linkable line anchors, inline comment forms, and the run-log tail. React
  components hold that state more simply than htmx fragments plus per-page scripts.
- Vite gives a fast dev server and a static build. Plain JSX skips a TypeScript toolchain.
- Tailwind v4 keeps styles next to the markup, light/dark included.
- highlight.js from npm replaces a vendored copy.
- A dependency-free `node:http` server serves `dist/` and proxies `/api`, so the browser
  talks to one origin and the backend stays a JSON API.
- Node 22 is an LTS line, and npm ships with Node, so there is no extra package manager.

### 4.3 Decisions

**Runs are spawned by the app (option b).** The app owns the whole lifecycle: Run, Retry,
Stop, and rework on Request changes. Running `/factory` from my own terminal is on the Later
list.

**Runs bill against my Pro subscription, not the API.** A run is my own `claude` CLI,
logged in through claude.ai, running on my machine. It uses the same Pro limits as my
interactive sessions.
- The app removes `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, and every `CLAUDE_CODE_USE_*`
  provider variable from the run's environment. With any of them set, `claude -p` would
  quietly bill per token or route to Bedrock or Vertex.
- Before every run, the app runs `claude auth status` with the same environment and working
  directory, which carries the chosen Claude account's `CLAUDE_CONFIG_DIR` (§4.6). Only a result of
  `"authMethod": "claude.ai"` counts as logged in. The app header shows the active account's
  plan, `subscriptionType: "pro"`.
- **Every logged-in account is usable; the run picks one at start.** By default, **Auto**: the
  active account, shown as **preferred** on Settings, unless its latest usage snapshot (from its
  last run's `rate_limit_event`) says it is low, then the account with the most headroom. Low
  means limited (a window's status isn't allowed, or the snapshot's `limited` flag before its 5h
  window resets), 5h utilization at or above `FIVE_HOUR_LOW` (80%), or 7d at or above
  `SEVEN_DAY_LOW` (90%); both constants live in `lib/account_choice.py`. A window whose reset time
  has passed counts as 0%. Order: the preferred one when not low (with no snapshot it isn't low),
  then accounts with a snapshot by lower 5h, lower 7d, lower id, then accounts with no snapshot
  yet, by id. Auto checks each in turn with `claude auth status` and runs on the first that is
  logged in. When none is and some are low, the run is refused with `409 all accounts near their
  limits: a@x 5h 92% (resets 14:10), b@y limited (resets Nov 15 16:00)`, one entry per low account
  (reset times in the server's local time, the date added past 24 h). With no account logged in
  and none low, it is `409 not on subscription auth`; with no accounts at all, claude isn't called.
- **Or I pick the account** for one run: the task page's Run menu, or `fctl run <id> --account
  <id|email>` (body `{"account_id": 2}`). It runs even when low or limited; a logged-out one is
  refused with `409 Claude account b@y isn't logged in to claude.ai; …`, an unknown id with `422
  no Claude account #99`. Run next, Retry, and rework's run always use Auto, so a retry after a
  limit moves to another account.
- **Everything about a run uses its own account** (`runs.account_id`): its env and trust write,
  the takeover command, and the transcript copy, whichever account is preferred later. A run that
  fails with a limited snapshot gets the error `limited on b@y, resets at 16:00`. Switching
  accounts mid-run is out of scope: the limited run fails, and Retry picks another via Auto.
- Runs never use `--bare`, which accepts only API keys, or the Agent SDK, which needs an API
  key. Headless `claude -p` is the only way a run starts.
- There is no dollar budget, because the Pro usage limits are the budget. That is why a global
  cap, `max_concurrent_runs` (default 2, editable on Settings), limits how many runs go at once
  (§4.4).

**The scheduler runs inside the backend.** (104) An automation can have one schedule, a 5-field cron set on the
Scheduler page (`schedules`, `docs/data-model-and-api.md §5.1`). No crontab, no second process.
- A daemon thread started with the app ticks each minute. Each tick starts every enabled schedule whose
  `next_run_at` has come, through the same path as **Run now** (§4.4), on the schedule's account (Auto when none),
  with `trigger = 'schedule'`.
- The tick first claims the time by moving `next_run_at` to the next match, so two ticks never start it twice, and a
  Pause or edit made during the start is kept. Ticks run one after another, so a slow start delays the next tick.
- When the start can't happen, the time is skipped: the automation's previous run is still running (`run #43 of
  Security audit is still running`), the run cap is hit, or the start is refused (not on subscription auth, all
  accounts near their limits, the chosen account logged out, the skill not committed on main, a wt or spawn
  failure). The reason and its time are stored in `last_skip` and `last_skip_at`, only the latest one, and the
  Scheduler page shows them. A started run clears them.
- Times missed while the app was down are not caught up: on start, after the runs sweep, each enabled schedule
  gets its next time from now, with no run and no skip.
- The cron is read in the server's local time, the backend process's `TZ` (in Docker usually UTC), as the reset
  times in refusals are. There is no setting for it. Stored times stay UTC. A wall time that doesn't exist that day
  (the spring-forward gap) is skipped; one that happens twice (fall-back) runs at the first.

**Agents call the app through the `fctl` CLI.**
- Not curl. Escaping markdown and multi-KB diffs as JSON inside Bash is fragile, and every
  prompt would have to repeat URLs and headers. Capturing a diff that includes untracked
  files takes several git steps, and those belong in one tested place, not in seven prompts.
- Not MCP. It would need a server and its registration for every session, and tool
  permissions for headless runs. It is also harder to try out by hand.
- `fctl` works from any subagent that has Bash. One allowlist covers it in headless runs.
  Markdown goes in on stdin: a heredoc by hand, a file under `.fctl/` in a run (§4.4). I can run the
  exact same commands in a shell.

**Spec, build, and review content lives in the DB only.**
- It is a single source of truth, and the UI needs it in the DB anyway.
- Markdown files on disk would land in the worktree and show up in the very diff under review.
- Agents still "get context from files, not the conversation". `fctl show 12` prints the
  same markdown the job folders used to hold.

**The builder works in a worktree.** Several tasks can run in parallel, and my main checkout
is never touched. The branch is created but gets no commits.

**Changes vs the file-based factory**
- There is no merge to main. Approver APPROVE moves the task to review · human_review, and
  only my Approve moves it to done.
- Agents make no commits. git write commands are denied in runs (§4.4). I commit and merge by
  hand or with Create PR and Merge PR (§3.7), which the app runs only on my click, through the
  git adapter with timeouts (60 s local, 120 s for push, fetch, and gh).
- `board.json`, `dashboard.html`, and `jobs/*` are replaced by the DB and the API. Stages
  are set only by the orchestrator through `fctl stage`, the same way the orchestrator was
  the only writer of `board.json`.
- `/factory approve` used to merge. Now it only marks the task done.
- `/factory <feature>`, `next`, and `rework` become app actions (§7.2). The skill has a
  single entry point, `/factory <id>`, which continues from the task's current stage.

### 4.4 How a run is spawned
The run's worktree comes first. The first run on a task creates it with worktrunk; a later run
(Retry, rework) reuses the stored one. Either way the app then copies the main checkout's
gitignored files in, before the auth check:
```
wt -C ~/code/api-server switch --create factory/12-rate-limit-login --base main \
   --no-cd --no-hooks --format json                    # first run only
wt -C ~/code/api-server/.claude/worktrees/12-rate-limit-login step copy-ignored
```
- Each `wt` call gets `WORKTRUNK_CONFIG_PATH` pointing at a config file the app writes for that
  one call, so my own worktrunk config is never read or written. It sets `worktree-path` to
  `<repo>/.claude/worktrees/<id>-<slug>` (the path and branch stay as before worktrunk), and
  `[step.copy-ignored] exclude = [".venv/", ".claude/worktrees/", ".claude/settings.local.json",
  ".fctl/"]`. A venv holds absolute paths, so the builder runs `uv sync` (or the repo's install
  step) when the tests need it. My `settings.local.json` would add its permissions and hooks to the
  run's `--allowedTools`, and old `.fctl/` drafts are stale. A repo's `.worktreeinclude` narrows the
  copy, as wt does. Files already in the worktree are skipped, so a reused worktree gets only
  what's new. The path in wt's JSON must be the expected one, else
  `409 wt put the worktree at <path>, expected <path>`.
- The copy follows the main checkout's ignore rules, but the worktree has the default branch's. Any
  file the copy adds that the worktree doesn't ignore (say an uncommitted `.gitignore` line in the
  main checkout) would reach the round's diff and a PR. The app lists the worktree's untracked files
  (`git ls-files --others --exclude-standard`) before and after the copy, deletes the new ones, and
  refuses: `409 conf/.env.local is ignored in the main checkout but not on main, so it was left out
  of the worktree: commit its .gitignore line on main, then run again`.
- `--no-hooks`: the app runs the copy itself and no wt hook, so this works without my config
  (Docker) and never waits on wt's approval prompt for project hooks.
- Refusals, each a `409` with no run row: `wt (worktrunk) isn't installed: brew install worktrunk,
  then run again`, `wt switch failed: <wt's first stderr line>`, `wt step copy-ignored failed:
  <…>`, and `wt switch timed out` (60 s) or `wt step copy-ignored timed out` (300 s). A worktree
  created before a refusal stays stored, so Retry reuses it and copies again.
- Agents never quote secrets from the copied `.env` in what they post, and gitignored files never
  reach a round's diff: `fctl submit` sends only files git doesn't ignore.

Then the spawn:
```
cd ~/code/api-server/.claude/worktrees/12-rate-limit-login
env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN FCTL_URL=http://127.0.0.1:4545 \
    CLAUDE_CONFIG_DIR=~/.workcell/claude-accounts/… \
claude -p "/factory 12" \
  --session-id 6f1c2e0a-…  --output-format stream-json --verbose --forward-subagent-text \
  --permission-mode acceptEdits --permission-prompts none \
  --allowedTools "Bash(fctl show *)" "Bash(fctl diff *)" "Bash(fctl spec *)" "Bash(fctl submit *)" \
                 "Bash(fctl verdict *)" "Bash(fctl comment *)" "Bash(fctl decide *)" \
                 "Bash(fctl stage *)" "Bash(fctl round *)" "Bash(git status *)" "Bash(git diff *)" \
                 "Bash(pytest *)" \
  --disallowedTools "Bash(git commit *)" "Bash(git push *)" "Bash(git merge *)" \
                    "Bash(git rebase *)" "Bash(git reset *)" "Bash(git checkout *)" \
  < /dev/null  > ~/.workcell/runs/41.jsonl 2>&1
```
- `env -u` stands for the app removing these variables from the run's environment. The app
  removes every `CLAUDE_CODE_USE_*` variable as well (§4.3).
- `CLAUDE_CONFIG_DIR` is the active Claude account's config dir (§4.6), for the auth check and the
  run alike, so the run bills to that account's subscription.
- After the auth check, the app sets `projects["<repo path>"].hasTrustDialogAccepted` in that
  account's `.claude.json` when it's missing. Nobody can answer the trust dialog in a headless run,
  and an untrusted repo's `.claude/settings.json` allow rules are ignored. Connecting the repo is the
  consent.
- Several tasks can run at once, each run with its own worktree, branch, log, pid, session, and
  account. A task has at most one running run (the `one_run_per_task` index): starting it again
  is refused with `409 run #41 is already running on #12; wait for it or stop it`. Across all
  projects, at most `max_concurrent_runs` runs go at once (the `settings` row, default 2, 1–10,
  editable on Settings). At the cap a start is refused with `409 2 runs active (#41 on #12, #42 on
  #14); the limit is 2. Wait, stop one, or raise it in Settings`. Lowering the cap stops nothing;
  new starts wait until the count drops under it. Pro limits are shared with my own sessions,
  and many parallel opus runs would use them up quickly.
- Each run remembers the account it started in (`runs.account_id`, chosen at start by Auto or
  my pick, §4.3), so its takeover command and transcripts use that account's config dir whichever
  account is active later.
- Each run's environment holds `FCTL_BACKEND_PORT` and `FCTL_FRONTEND_PORT`, two free loopback
  ports picked at start, so agents that start the app in parallel runs don't clash on 4545/3000.
- Parallel starts take turns on the main checkout: the `info/exclude` write, `wt switch
  --create`, and the trust write to `.claude.json` run under one lock. Copying the ignored files
  doesn't.
- The working directory is the worktree, so `acceptEdits` covers only that tree.
  `--permission-prompts none` denies anything not on the allowlist instead of hanging on a
  prompt. It also denies any Bash command over about 10,000 characters, which Claude Code can't
  parse to match a rule. So agents write long markdown to `.fctl/<name>.md` and redirect it in
  (`fctl spec 12 < .fctl/spec.md`), and the non-builder agents get Write for that.
- The test command comes from `projects.test_cmd`. Each `&&`/`||`/`;`/`|` part (split outside
  quotes) gets its own `Bash(<words> *)` rule, deduplicated in order: the part's words before the
  first flag. When that is only the program and the flag is followed by a value and a subcommand
  (`npm --prefix frontend ci`, or `npm --prefix=frontend ci`), the rule runs through them
  (`Bash(npm --prefix frontend ci *)`) instead of `Bash(npm *)`. Flag arity isn't known, so a flag
  followed by one word only (`npm -s test`) still gets `Bash(npm *)`. Extra commands a project needs go in its
  own `.claude/settings.json` `permissions.allow`. Denials show up in the run log.
- Agents can't call `fctl approve`, `run`, or `rework`, so a run can't approve its own work
  or start other runs.
- The process runs in its own process group. **Stop** sends SIGTERM to that group. Stopping
  `fctl serve` stops every run, and at startup any run still marked `running` becomes
  `failed: app restarted`.
- The task page shows a takeover command:
  `cd <worktree> && CLAUDE_CONFIG_DIR=<account dir> claude --resume <session-id>`, with the run's
  own account's dir; a run with no account (from before `runs.account_id`, or a deleted account)
  uses the active account's, or none when no account is active.
- When a run ends, on exit, on **Stop**, and in the startup cleanup (`failed: app restarted`),
  the app copies the run's Claude Code transcripts into `FCTL_HOME/transcripts/<run-id>/` and
  indexes each in `transcripts`. Claude Code prunes old transcripts and the worktree gets
  removed, so the copy is the record. They come from the worktree's folder under the run's own
  account's `<config dir>/projects/` (`runs.account_id`; a run from before that column uses the
  active account): the run's own session, its teammates, and their subagents. Make preferred and
  Disconnect stay refused while any run is active. A failed copy leaves that file out and never
  fails the run.

**An automation's run (102).** **Run now** on an automation's row (or `fctl automation run <id>`) runs its compiled
skill on the repo itself, with no board task:
```
wt -C ~/code/api-server switch --create automation/security-audit-1a2b3c4d --base main \
   --no-cd --no-hooks --format json                    # every run: a fresh worktree
wt -C ~/code/api-server/.claude/worktrees/automation-security-audit-1a2b3c4d step copy-ignored
cd ~/code/api-server/.claude/worktrees/automation-security-audit-1a2b3c4d
claude -p "/security-audit" --session-id 1a2b3c4d-…  …    # the same flags and tool lists as a task run
```
- The checks: the automation exists (404), is an automation and not a workflow (409), the run cap, then its
  `.claude/skills/<slug>/SKILL.md` committed on the default branch (409 naming Write to repo and the commit). Then
  the worktree and the copy, then the account and auth, as for a task run.
- Every run gets its own worktree and branch, named by the session id's first 8 characters, since the run's id
  doesn't exist yet. Two runs of one automation run side by side; only the cap limits them, and it counts both
  kinds. A refusal after the worktree is made removes it again (`wt remove`, then `git branch -d`), so failed
  attempts leave nothing behind. After the run, the worktree and branch stay.
- The run row has no task: `kind = 'automation'`, `factory_id`, `trigger = 'manual'` (or `trigger = 'schedule'`
  when the scheduler started it, §4.3), and its own `worktree_path`, where the transcripts are collected from. No task moves and no event is written. The log,
  usage snapshot, failed-run error, Stop, and the startup sweep work as for a task run.
- The prompt is `/<slug>` with no argument. The compiled SKILL.md is still the task orchestrator, which expects a
  task id; a task-free automation template is a follow-up.

### 4.5 Local safety
Single user and no auth still need these, because the API can start processes that edit code.
- Both servers, `fctl serve` and the frontend server, bind `127.0.0.1` by default.
- Docker: inside their containers both bind `0.0.0.0`. `compose.yaml` publishes them only on
  `127.0.0.1` (`127.0.0.1:4545`, `127.0.0.1:3000`), and an override that changes them with
  `ports: !override` keeps `127.0.0.1` (§4.6).
- Every mutating request must carry `X-Requested-By: fctl`, and the `Host` must be
  `127.0.0.1` or `localhost`. That blocks CSRF from web pages and DNS rebinding. `fctl` and
  the SPA's fetch wrapper both send the header. One GET writes: the board's view-model
  (`GET /api/pages/projects/{id}`) syncs `factory/` when its files change (058), so it skips
  that sync, not the page, when the browser sends `Sec-Fetch-Site: cross-site`.
- The frontend server (`frontend/server.js`) applies its own Host check: `127.0.0.1` or
  `localhost`, else `403`. It proxies `/api/*` to `FCTL_API_URL` with `Host: 127.0.0.1`, and
  passes the browser's `X-Requested-By` through without adding it. This follows the CSRF
  rule above: the header has to come from the page's own code.
- The frontend server serves files only inside `dist/`, falling back to `index.html`.
- Markdown (READMEs, agent output, project context, transcripts) is rendered with raw HTML
  off. The code viewer escapes everything.
- The SPA inserts HTML only from the backend's `*_html` fields and highlight.js output.
  Everything else renders as text, because React escapes it.
- The code page resolves paths inside the project root only: no `..`, and no symlinks that
  point outside it. Its `?branch=` accepts only a listed branch, passed to git by its full
  refname (`refs/heads/x`, `refs/remotes/origin/x`), and only paths that branch's tree lists.
- Create factory and Write to repo write only under `<repo>/.claude/`. Before any write, every
  target must resolve inside the project, and no path component from `.claude` down to it may be
  a symlink (a broken one included), or the request is refused with `409` and nothing is written.
- The server rejects with `413` patches over 5 MB, a project's pinned context or any one
  context card over 16 KB (`MAX_CONTEXT`), and a project's context over 64 KB in all: the
  pinned context plus every card, in UTF-8 bytes (`MAX_CONTEXT_TOTAL`).
- A path read (Context page → **Add from path**, **Reload from path**) reads on the backend's
  machine, where in Docker only mounted folders exist. It takes only `.md`, `.markdown`, and
  `.txt` regular files, symlinks followed: the file given, or the ones directly in the folder
  given, never subfolders. Each is at most 16 KB, at most 50 per folder
  (`MAX_CONTEXT_FILES`), and must be UTF-8, or the whole read is refused. It writes nothing to
  disk. Uploads go through the same 16 KB and extension checks, and their name never touches
  the filesystem.
- `fctl import-factory`, and the board's sync of `board.json` and `backlog.md`, reads only
  inside `<project>/factory/`, which must resolve inside the project root. Every file it reads
  must resolve inside `factory/` and be a regular file, or it counts as missing, and a file
  over 5 MB is refused with `413`.
- A task bundle import (`POST /api/projects/{id}/import`) refuses a body over `MAX_BUNDLE` (50 MB)
  with `413`, on its `Content-Length` and again as the stream comes in. Every zip entry must be a
  name the layout has (`task.json`, 031's job files, and `transcripts/…` files `task.json` lists),
  with no absolute path, no `..`, no symlink, and no encryption, or it is refused with `422`. The
  entries' declared sizes may sum to `MAX_UNPACKED` (500 MB) at most, else `413`. It unpacks into
  a temp folder that is removed afterwards. Export leaves transcripts out unless asked
  (`?transcripts=1`), since they can hold paths, env, and secrets.
- Plane sync (109) is the one outbound call the backend makes itself: only to the project's saved
  Plane API URL (http or https, no `user:pass@`), only on Settings' **Sync now** and on approving a
  task imported from Plane with *Mark done in Plane* on. Redirects aren't followed, so the key
  can't be forwarded to another host. The API key is stored in plaintext in the app DB
  (`projects.plane_api_key`), like the rest of `factory.db`, and is write-only: no API response or
  page view-model returns it (only `plane_key_set`), it isn't logged or put in any error detail,
  and task bundles (`fctl export`) don't carry it. It travels only as the `X-API-Key` header; with
  an `http://` URL to a non-local host that header goes in the clear.
- Transcript text is shown escaped. Text blocks go through `lib/markdown.render` with raw HTML
  off, and the SPA inserts only their `*_html`. Tool inputs, tool results, and thinking are
  plain text. `/api/transcripts/{id}/raw` serves only files that resolve inside
  `FCTL_HOME/transcripts/`, and the copy skips symlinks in Claude Code's folder.

### 4.6 Containers
`docker compose up` runs the app (§3.0).
- **compose.yaml** has two services. `backend` runs `fctl serve --host 0.0.0.0` with
  `FCTL_HOME` on a named volume. `frontend` runs `node server.js` with `HOST=0.0.0.0` and
  `FCTL_API_URL=http://backend:4545`. Both have healthchecks. compose.yaml publishes
  `127.0.0.1:4545:4545` and `127.0.0.1:3000:3000` itself, so `fctl` on the host keeps using 4545
  and no override is needed to reach the app (118).
- **Override.** Optional: `compose.override.example.yaml` is copied to `compose.override.yaml`,
  which is gitignored, for other host ports, the uid:gid, project mounts, and a custom image.
  Compose concatenates `ports` across files, so the example writes `ports: !override` (Compose
  v2.24.4+) to replace the defaults rather than add to them. A changed backend port means host
  `fctl` needs `FCTL_URL=http://127.0.0.1:<port>`.
- **Mounts.** The override mounts my project roots at the same absolute path, because
  projects store host paths from `fctl connect`. The backend runs as my uid:gid, so worktree
  files stay mine and git doesn't refuse them with "dubious ownership".
- **Login.** Runs need a one-time `docker compose exec backend claude auth login`, and the
  container's `~/.claude` sits on a named volume so the login survives restarts. My host
  login can't be reused: macOS keeps it in the Keychain, which the container can't read.
  That `~/.claude` is the first Claude account, the one this command signs in. The Settings page
  (`/settings`) lists the accounts and does the same login from the browser: it shows claude's
  sign-in link and passes the pasted code to claude. **+ Add account** logs in to a fresh config
  dir under `FCTL_HOME/claude-accounts/`. Each run uses its own account's `CLAUDE_CONFIG_DIR`,
  picked by Auto from the preferred (active) account or chosen per run (§4.3), and **Make
  preferred** sets the preferred one. **Disconnect** runs `claude auth logout` in the account's dir and
  removes the account, deleting its dir only if it is under `claude-accounts/`. Make preferred and
  Disconnect are refused while a run is active. §4.3's env stripping and auth check are unchanged.
- **Image.** The backend image has git, uv, node, a pinned worktrunk (`wt`, built from a fixed
  crates.io version with `cargo install --locked`, so every crate is sha256-checked), and the
  `claude` CLI. Anything else a project's test command needs goes in a custom image, set in
  compose.override.yaml.
- **No gh login.** The image has no `gh` and no GitHub login, so Create PR and Merge PR (§3.7)
  are refused in Docker with a hint to create the PR from the host.
- **Takeover.** The session lives in the container, so §4.4's takeover command becomes
  `docker compose exec -w <worktree> -e CLAUDE_CONFIG_DIR=<account dir> backend claude --resume <session-id>`.

### 4.7 Code layout
The backend under `src/workcell/` is split into layers:

```
src/workcell/
├── server/         create_app(), lifespan, the §4.5 middleware, domain error → HTTP mapping, deps.py providers
├── controllers/    one APIRouter per resource: reads the request, calls a handler
├── handlers/       use cases as plain functions, one module per resource
├── dto/            pydantic request and response models, one module per resource
├── repositories/   all SQL, one class per table group, wrapping a connection
├── adapters/       subprocesses, each a Protocol plus its implementation, run with argument lists
│   ├── git.py      git
│   └── claude.py   the claude CLI
├── domain/         Status, Stage, and Reviewer enums, the §5.2 stage → status map, NotFound / Conflict / Invalid / TooLarge / Failed
├── lib/            pure parsers and renderers: patch split, diff rows, run log, transcripts, markdown, slug, context files
├── db/             connection, now(), and schema.sql, applied at startup
├── config.py       env and limits: data_dir(), claude_config_dir(), MAX_PATCH, MAX_VIEW, MAX_CONTEXT, MAX_CONTEXT_TOTAL, MAX_CONTEXT_FILES, MAX_BUNDLE, MAX_UNPACKED, MAX_GRAPH
└── cli/            fctl, stdlib only (§4.2)
```

Rules:
- Imports go one way. Imports inside a package are always fine. Across packages:

  | Package | May import |
  |---|---|
  | server/ | controllers, repositories, adapters, db, config, domain |
  | controllers/ | handlers, dto, domain, lib, `server.deps` (not `server.app`) |
  | handlers/ | repositories, adapters, dto, domain, lib, config |
  | repositories/ | db, domain, config |
  | adapters/ | domain, config |
  | dto/ | domain |
  | db/ | config |
  | lib/ | domain |
  | domain/, config.py | nothing |

- Only server/ and controllers/ import fastapi (or starlette). Handlers raise domain errors,
  and server/ maps them to `{"detail": …}`: `NotFound` → 404, `Conflict` → 409,
  `Invalid` → 422, `TooLarge` → 413, `Failed` → 500.
- SQL lives only in repositories/ and db/.
- Handlers get repositories and adapters as arguments. Controllers get them through
  `Depends` on the providers in `server/deps.py`, so tests can swap in fakes with
  `app.dependency_overrides`.
- One handler call is one transaction. A request gets one connection, which commits when
  the handler returns and rolls back if it raises, before the response goes out. Run handlers
  commit before a spawn and record the exit after the request, so they open one transaction
  per step through `transaction()` in `server/deps.py`.
- tests/ mirrors `src/workcell/`, for example `tests/controllers/test_projects.py`.
  Each test subdirectory has an `__init__.py`.
- `tests/test_architecture.py` reads every module with `ast` and fails on a wrong import
  direction, fastapi outside server/ and controllers/, or SQL outside repositories/ and db/.
  A new edge changes this section and that test together.

---

## 9. MVP scope vs Later

**MVP**
- `fctl serve`, `fctl setup`, and the CLI in §7.2.
- Workspaces, projects, and `/factory-connect`.
- Create factory (templates → `.claude/`).
- Factory designer: named factories per project, designed on a canvas, with any reviewer set (§3.2), each a
  workflow or an automation.
- Tasks, the board with drag and drop, Run / Run next / Stop / Retry, and run logs.
- **Run now** on an automation: a headless run on the repo, with no task (§4.4).
- Scheduled runs: an automation's schedule on the Scheduler page, started by the backend's scheduler with
  `trigger = 'schedule'` (104, §4.3).
- Subscription-only runs with the auth check (§4.3), one per task, up to a global cap at once.
- Headless runs in worktrees, rework on Request changes, and takeover by
  `claude --resume`.
- Review page: rounds, verdict chips, unified diff, inline comments, Approve, Request changes,
  and Create PR / Merge PR (§3.7).
- GitHub issues sync (108): project Settings' **Sync now** imports the repo's open issues (optionally one
  label's) as Backlog tasks through `gh issue list`, and Create PR's body says `Closes #<n>` for them.
- Plane sync (109): project Settings' **Sync now** imports a Plane project's backlog, unstarted,
  started, and completed work items into Backlog, In progress, and Done (131; plane.so or
  self-hosted, REST API v1). A task the factory never ran follows its item's column on each sync
  (Plane wins); one with a run or a round is left alone. And, when *Mark done in Plane* is on,
  approving such a task sets its item to the project's first completed state. While
  a project's board is open, it also syncs periodically (128: on open, then every 30 s, at most one Plane pull
  per project per 30 s). No webhooks, background sync with no board open, pushing tasks to Plane, or `fctl`
  command; the key isn't in an OS keychain.
- `/factory-submit` for changes made without the factory.
- Dashboard, project code page with README landing and a branch picker.
- The local safety measures in §4.5.

**Later**
- Running `/factory <id>` from my own terminal against the same API (option a). Needs a
  `fctl worktree <id>` helper.
- On rework, resuming the previous session (`--resume`) so the builder keeps its memory.
- `claude --bg` with `claude attach` to watch or join a live run.
- Split diff view, interdiff ("changes since round N"), suggestion blocks, resolving comment
  threads.
- A run queue, and parallel runs if I move to Max or to an API key. With an API key, add
  `--max-budget-usd` budgets and per-run cost from the `result` event's `total_cost_usd`.
- Detecting the usage-limit error so the card shows the reset time.
- Switching agents to sonnet if opus uses up Pro limits too fast.
- A warning on Approve if the worktree changed since the latest snapshot.
- A worktree cleanup button for tasks that never go through Merge PR.
- SSE instead of polling, and desktop notifications when a review is waiting.
- Factory template upgrades with a 3-way merge.
- `fctl export` of a task to markdown, search, labels, and priorities.
- Worktree browsing on the code page.
- `fctl` schedule commands, notifications for skipped scheduled times, and Create PR from an automation's branch.

---

## 10. Open questions & assumptions

### Assumptions
1. The file-based bootstrap factory is the "factory example" this app runs. Its loop, agents, and rules carry over
   except for §4.3.
2. "max 2 rounds" means at most 2 agent review rounds per run. If round 2 still has CHANGES,
   the approver runs and must ESCALATE. A rework run gets its own 2.
3. The factory files must be committed on `default_branch` before the first Run, because
   worktrees branch from it. The app shows the command; agents never commit, and the app
   commits only a task's worktree, and only when I click Create PR (§3.7).
4. Worktrees live in `<repo>/.claude/worktrees/<id>-<slug>` (Claude Code's own convention),
   created by worktrunk (`wt switch`) and filled with the main checkout's gitignored files except
   `.venv/` (`wt step copy-ignored`, §4.4). Worktrees git made before worktrunk keep working and
   get the copy on their next run. The app adds `.claude/worktrees/` and `.fctl/` (agents' text
   for fctl's stdin, §4.4) to `.git/info/exclude`, so the main checkout stays clean and no
   tracked file changes.
5. Each round's snapshot is the full diff against `HEAD`, which is the base, because agents
   never commit.
6. Rework starts a fresh session. The builder gets its context from the app, not from
   memory.
7. Runs use my Claude Pro subscription through my normal Claude Code login, checked as
   `authMethod: claude.ai`, `subscriptionType: pro` (§4.3). They share usage limits with my
   interactive sessions.
8. A task has one active run at most, and at most `max_concurrent_runs` (default 2) run at once
   across all projects. Stopping the app stops all runs.
9. Task ids are global integers, the runs' reviewer set is fixed (security, ux, ui, code), and
   the port is 4545. A factory design's reviewers are stored in its graph only.
10. Approve means done, whether or not I have committed yet. I commit and merge by hand or
    with Create PR and Merge PR.
11. The app runs on macOS or Linux. `git`, `wt` (worktrunk: `brew install worktrunk`), `claude`,
    and `uv` are on PATH.
12. Reviewer agents may leave inline comments, and they render like mine.
13. Polling every 3 s is fast enough. There are no websockets in the MVP.
14. The agents keep the bootstrap factory's models: opus for spec-writer, builder, security, and
    approver; sonnet for ux, ui, and code. Changing that later means editing one `model:`
    line per agent file.
15. A run that hits the Pro usage limit fails like any other run: the card shows "stalled",
    and I Retry once the limit resets. Detecting the limit itself is on the Later list.

### Open questions
1. Does `claude -p "/factory 12"` reliably invoke a project skill in print mode? If not, the
   prompt becomes "Use the factory skill on task 12". This needs verifying with the
   installed CLI before implementation. The flags themselves are checked against
   `claude --help`.
2. Should Approve be blocked until the worktree branch has a commit? It's not blocked in
   this design, to keep "commit myself" fully manual.
