---
name: factory-preview
description: Run a Workcell task's change in its app, from the task's worktree, on free loopback ports with throwaway data, and reply with the link to open. Use as "/factory-preview <task-id>", and "/factory-preview <task-id> stop" (or "stop the preview") to shut it down.
---

# /factory-preview $ARGUMENTS

Start the app of a task's worktree so I can try the change in my browser, or stop that preview.
`$ARGUMENTS` is `<id>` to start, `<id> stop` to stop. No id → ask me for one.

Everything this skill keeps lives in one folder outside the worktree, the preview dir:
`dir="${TMPDIR:-/tmp}/factory-preview-<id>"`, holding `home/` (the temp data), one `*.log` per
process, `pids` (one PID per line), and `url`.

## Start: /factory-preview <id>

1. **Find the worktree.** Run `fctl show <id>` and read its header.
   - No `Worktree: <path>` line → say the task has no worktree (a task from `/factory-submit`:
     its change is in the tree it was submitted from, or a task that has never run) and stop.
   - The path is gone from disk (`test -d <path>` fails) → say so and stop.
   - A run is active on the task: `fctl service status` lists it under `active runs:` as
     `run #N on #<id>`, or the task's page shows it running. Then warn me that the worktree is
     mid-change and go on only on my word.
   - The preview dir already has a `pids` file whose processes are alive → reply with the link
     in its `url` file and don't start another.
2. **Find how to start the app**, in this order, and use the first that tells you: the
   `## Project context` in `fctl show`, then the worktree's CLAUDE.md, README, package.json
   scripts, docker-compose file, and Procfile. Still unclear → ask me. Don't guess.
3. **Install what's missing in the worktree**: `uv sync` for a Python project with a
   `pyproject.toml`, and `npm ci` (in the folder with `package.json`) when `node_modules` is
   absent. The worktree usually has `.env` and `node_modules` copied in, but not `.venv`.
4. **Pick free loopback ports, never the repo's default ones**: my own copy of the app may
   already run there (for Workcell, 4545 and 3000). Ask the OS for a free port, e.g.
   `python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'`.
   Bind to `127.0.0.1` only, never `0.0.0.0`. Point the frontend at the preview's backend, not
   mine. For Workcell: `uv run fctl serve --port <backend>` and
   `PORT=<frontend> FCTL_API_URL=http://127.0.0.1:<backend> node frontend/server.js`
   (build the frontend first with `npm --prefix frontend run build` if `frontend/dist` is missing).
5. **Never touch my data.** When the app keeps state in a folder or DB set by env, point it at
   `$dir/home`. For Workcell that is `FCTL_HOME="$dir/home"`, then `FCTL_HOME="$dir/home" uv run
   fctl seed` so the pages have something to show. Also start its backend with
   `env -u CLAUDE_CONFIG_DIR`, and never `export FCTL_URL` at it. Not sure where the data lives →
   ask me.
6. **Start in the background** from the worktree, each process with its log in the preview dir
   (`nohup … > "$dir/backend.log" 2>&1 & echo $! >> "$dir/pids"`). Wait until the URL answers
   (`curl -sf`), polling for at most about 60 s. On failure show the last 30 lines of each log,
   then stop what you started (as in Stop below).
7. **Reply with the link**, `http://127.0.0.1:<port>/…`, deep-linked to the page the change
   touches when the spec or the diff (`fctl diff <id>`) makes that clear, and write it to
   `$dir/url`. Say how to stop it: `/factory-preview <id> stop`.

## Stop: /factory-preview <id> stop, or "stop the preview"

8. Kill only the processes listed in `$dir/pids` (and their children, e.g. `pkill -P <pid>`
   then `kill <pid>`), never anything else on those ports, then delete the preview dir
   (`rm -rf "$dir"`). Confirm that no listed process is left. No preview dir → say nothing is
   running for that task.

## Rules

9. No edits to tracked files, no git writes (no add, commit, stash, checkout, reset), and no new
   untracked files in the worktree that aren't gitignored: a rework round's `fctl submit` would
   pick them up. Logs, PIDs, and temp data go in the preview dir, outside the worktree. Installs
   (`.venv`, `node_modules`) and build output the repo already ignores are fine.

If fctl fails with `can't reach … — is "fctl serve" running?` → ask me to start `fctl serve`.
Don't start my app yourself; the preview never replaces it.
