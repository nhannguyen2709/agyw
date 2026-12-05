# agyw

Run Gemini (or any model Google's Antigravity CLI `agy` serves) as background jobs from any project, watch them in a
terminal UI, and read their answers. Built for an orchestrating agent (Claude Code) and its user.

agyw is an independent wrapper around the `agy` command line. It is not made, endorsed or supported by Google; you
need `agy` installed and signed in, and the jobs use your own Antigravity plan.

```bash
uv tool install --editable ~/tools/agyw      # puts `agyw` on PATH; edits here apply at once
# or, on another machine: uv tool install git+https://github.com/nhannguyen2709/agyw
agyw ui                                      # this project's jobs; `a` for every project
agyw run --model gemini-4-neon-xhigh "Review docs/pipeline.md for errors"   # prints a job id
agyw wait <id>                               # blocks, then prints the header, the answer and git status
```

## Commands

| Command | What it does |
|---|---|
| `agyw run [REQUEST \| -] [--ask] [--model M] [--dir D] [--follow-up JOB] [--wait]` | start a job (stdin when no request) |
| `agyw wait JOB [--timeout S]` | block until it ends; exit 0 done, 1 failed or cancelled, 3 timeout |
| `agyw show JOB [--steps]` | header, answer, git status; or one line per step |
| `agyw log JOB [-f]` | each step as it finishes: tool calls with output, the model's text |
| `agyw list [--all]`, `agyw cancel JOB`, `agyw models`, `agyw usage` | |
| `agyw ui [--all]` | the terminal UI |

JOB is an id, a unique prefix, or its 4-character suffix.

The UI's keys: `n` new job, `f` follow up (same conversation), `x` cancel, `o` open the conversation in agy itself,
`y` copy the answer (OSC 52), `a` this project or all, `1`-`4` the Answer / Steps / Request / Info tabs, `q` quit.

## What the model gets

agy runs headless on the host as you, in `--dir` (`--mode plan` for `--ask`, else `accept-edits`). By default agy's
own permission rules apply, and since nobody is there to approve a request, an action that needs approval is refused.
Every prompt starts with a title line and notes: read the project's `AGENTS.md` / `CLAUDE.md` / `GEMINI.md` first
(those found in the directory and its git root), check `nvidia-smi` before using a GPU and never stop others'
processes, log long jobs to files, cite numbers, and report what changed. `~/.config/agyw/config.toml`:

```toml
model = "gemini-4-neon-high"             # default model
notes = "One more line every prompt gets."
full_access = false                      # see below
```

> **Warning: `full_access = true`** runs agy with `--dangerously-skip-permissions`. The model then acts as you with
> no approvals and no sandbox: any shell command, any file you can read or write, the network, your credentials and
> your GPUs, in whatever directory you give it. Turn it on only on a machine and account where you accept that. Each
> job records its setting (`agyw show` prints `full access`; the UI's Info tab shows it).

## Design

The only state is one folder per job in `~/.local/state/agyw/jobs/<id>/`, each file with one writer:

| File | Written by |
|---|---|
| `meta.json`, `request.md`, `prompt.md` | `Store.start`, once, before the runner starts |
| `pid`, `events.jsonl`, `stderr.log`, `exit` | the job's runner (`python -m agyw.runner`), for the job's life |
| `cancelled` | `Store.cancel` |

A job's state (running, done, failed, cancelled, lost) is derived from these files, never stored. `events.jsonl` is
agy's own `--output-format stream-json` output (documented, unlike agy's internal transcripts), folded by
`events.fold` into steps and the result. The runner is detached (its starter exits at once), leads its own session,
and runs agy as its child, so `cancel` stops both with one `killpg`. There is no daemon: the CLI and the UI are
readers of the same folders, and a job outlives both. Jobs are grouped by project: the main checkout of the
directory's git repository, so worktrees count as their repository.

Modules: `config` (paths, defaults), `agy` (agy's command line, models, quota), `prompt` (rule files, the notes,
which rule files were read), `events` (stream folding), `store` (jobs), `runner`, `render` (CLI text), `cli`, `tui`
(Textual).

## Claude Code skill

`.claude/skills/agyw/SKILL.md` tells Claude Code how to start, wait on, follow up and check agyw jobs. Link it once
per machine so every project sees it:

```bash
ln -s ~/tools/agyw/.claude/skills/agyw ~/.claude/skills/agyw
```

## Licence

MIT, see `LICENSE`.

## Tests

`uv run --group dev pytest -q`: a fake agy (`tests/fake_agy.py`) emits the same stream-json events, so the tests
cover start, wait, follow-up, cancel, failure, project grouping (worktrees included), the CLI and the UI (driven
headless by key presses) without spending quota.
