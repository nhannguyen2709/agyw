"""Plain-text views of a job, for the CLI (and for an orchestrating agent reading the CLI)."""
from __future__ import annotations

import subprocess
import time

from agyw import store
from agyw.events import summary
from agyw.store import Job


def duration(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}h{s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"


def age(created: float) -> str:
    return duration(time.time() - created) + " ago"


def tokens(job: Job) -> str:
    t = job.run().tokens
    return f"tokens in/out/thinking {t.get('input_tokens', 0)}/{t.get('output_tokens', 0)}/{t.get('thinking_tokens', 0)}" if t else ""


def header(job: Job) -> str:
    m = job.meta
    run = job.run()
    mode = ("ask" if m.ask else "work") + (", full access" if m.full_access else "")
    lines = [f"job {m.id}  {job.state}  {m.model}  {mode}  {duration(job.seconds)}  {tokens(job)}".rstrip(),
             f"dir {m.dir}"]
    conv = job.conversation
    if conv:
        lines.append(f"conversation {conv}  (open in agy: cd {m.dir} && agy --conversation {conv})")
    rules = job.rules_read()
    if rules:
        lines.append("rule files read: " + ", ".join(f"{p} {'yes' if ok else 'NO'}" for p, ok in rules.items()))
    if job.state == store.RUNNING:
        cur = run.current()
        lines.append(f"now: step {cur.index}, {summary(cur, 120)}" if cur else "now: starting")
    lines.append(f"follow up: agyw run --follow-up {m.id} '...'")
    return "\n".join(lines)


def full(job: Job) -> str:
    parts = [header(job), "---", job.run().answer or "(no answer yet)"]
    problems = []
    if job.state in (store.FAILED, store.LOST):
        problems.append(f"job {job.state} (exit {job.exit_code})")
    result = job.run().result or {}
    if result.get("status") not in (None, "SUCCESS"):
        problems.append(f"agy status {result.get('status')}")
    denied = result.get("denied_actions") or result.get("deniedActions")
    if denied:
        problems.append(f"agy denied {len(denied)} action(s)")
    err = "\n".join(l for l in job.stderr.splitlines() if "Fetching available models" not in l).strip()
    if err:
        problems.append("stderr: " + err[-800:])
    st = subprocess.run(["git", "-C", job.meta.dir, "status", "--porcelain"], capture_output=True, text=True)
    if job.finished and st.returncode == 0:
        changed = st.stdout.splitlines()
        parts += ["---", f"git status in {job.meta.dir} ({len(changed)}): " + ("; ".join(changed[:40]) or "clean")]
    parts += [f"WARNING: {p}" for p in problems]
    return "\n".join(parts)


def steps(job: Job, width: int = 200) -> str:
    out = []
    for s in sorted(job.run().steps.values(), key=lambda s: s.index):
        mark = "…" if s.state != "DONE" else " "
        secs = f" ({s.seconds:.1f}s)" if s.seconds else ""
        out.append(f"{s.index:3d}{mark} {summary(s, width)}{secs}")
    return "\n".join(out)


def row(job: Job) -> str:
    m = job.meta
    return f"{m.id}  {job.state:9}  {m.model:24}  {age(m.created):>12}  {m.title}"
