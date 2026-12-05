"""What every prompt starts with, and which of the project's rule files the model opened."""
from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from agyw.events import Run

RULE_NAMES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")


def project_root(d: str | Path) -> Path:
    """The git top level of d (a worktree's own root), or d itself."""
    r = subprocess.run(["git", "-C", str(d), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else Path(d).resolve()


def project_of(d: str | Path) -> Path:
    """The project jobs are grouped by: the main checkout of d's repository, so every worktree of a repository
    counts as one project; d's top level outside git."""
    r = subprocess.run(["git", "-C", str(d), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                       capture_output=True, text=True)
    common = Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None
    if common is not None and common.name == ".git":
        return common.parent
    return project_root(d)


def rule_files(d: str | Path) -> list[Path]:
    """AGENTS.md / CLAUDE.md / GEMINI.md in d and in its project root, d's first."""
    seen, out = set(), []
    for base in (Path(d).resolve(), project_root(d)):
        for name in RULE_NAMES:
            f = base / name
            if f.is_file() and f.resolve() not in seen:
                seen.add(f.resolve())
                out.append(f)
    return out


def title_of(request: str) -> str:
    first = next((line.strip() for line in request.splitlines() if line.strip()), "untitled")
    return first[:80]


def build(request: str, ask: bool, d: str | Path, notes: str = "", full_access: bool = False) -> str:
    rules = rule_files(d)
    lines = [f"[agyw] {title_of(request)}", "", "[Notes from the agent that runs you]"]
    n = 0

    def note(text: str) -> None:
        nonlocal n
        n += 1
        lines.append(f"{n}. {text}")

    if rules:
        names = ", ".join(str(f) for f in rules)
        note(f"Before anything else, read these project rule files in full: {names}. Follow any imports in them "
             "(a line like `@AGENTS.md`). They are this project's rules: follow them over your own defaults.")
    if full_access:
        note("You run headless with full access to this machine: shell, files, network and any GPUs.")
    else:
        note("You run headless under agy's permission rules, with nobody to approve a request: if an action is "
             "refused, carry on without it and say what you could not do.")
    note("If GPUs are shared with other users, check what is running (`nvidia-smi`) before you use one and never stop "
         "someone else's process.")
    note("In this headless run, output from subagents, swarms and background shell jobs is lost unless it goes to a "
         "file: run long jobs detached with a log file and report the log's path.")
    note("Numbers you state come from files you read or commands you ran, quoted with their source; mark estimates.")
    for extra in filter(None, (s.strip() for s in notes.splitlines())):
        note(extra)
    if ask:
        note("The caller wants your answer, not changes to files.")
    else:
        note("End with: the files you changed, every command you ran with its result (pass/fail and key output), and "
             "anything left undone or still running (with log paths).")
    if rules:
        note("Your last line: `RULES-READ: <the rule files you opened>`.")
    lines += ["", "[Request]", request]
    return "\n".join(lines)


def rules_read(rules: list[Path], d: str | Path, run: Run) -> dict[str, bool]:
    """For each rule file: did a read_file or a shell command name it?"""
    d = Path(d)
    out = {}
    for f in rules:
        forms = {str(f), str(f.resolve())}
        try:
            rel = f.relative_to(d)
            forms |= {str(rel), "./" + str(rel)}
        except ValueError:
            pass
        hit = False
        for s in run.steps.values():
            if s.kind != "tool":
                continue
            path = str(s.params.get("Path") or s.params.get("AbsolutePath") or "")
            cmd = str(s.params.get("CommandLine") or "")
            try:
                tokens = set(shlex.split(cmd)) if cmd else set()
            except ValueError:
                tokens = set(cmd.split())
            if path in forms or tokens & forms:
                hit = True
                break
        out[str(f)] = hit
    return out
