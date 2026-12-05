"""Jobs on disk: the only state agyw has. One folder per job under <state>/jobs/<id>/.

Who writes what (each file has one writer):
  meta.json, request.md, prompt.md   Store.start, once, before the runner exists
  pid, events.jsonl, stderr.log, exit   the runner (agyw.runner), for the job's whole life
  cancelled                            Store.cancel
A job's state is derived from these files, never stored.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from agyw import agy, config, prompt
from agyw.events import Run, fold

RUNNING, DONE, FAILED, CANCELLED, LOST = "running", "done", "failed", "cancelled", "lost"
STARTUP_GRACE = 30  # seconds a new job may lack a pid file


@dataclass(frozen=True)
class Meta:
    id: str
    title: str
    ask: bool
    model: str
    dir: str
    project: str
    created: float
    conversation: str | None = None   # the conversation this run continues
    parent: str | None = None         # the job it follows up
    full_access: bool | None = None   # agy ran with --dangerously-skip-permissions (None: a job from before the switch)


class Job:
    def __init__(self, path: Path):
        self.path = path
        self.meta = Meta(**json.loads((path / "meta.json").read_text()))
        self._run, self._offset = Run(), 0

    @property
    def id(self) -> str:
        return self.meta.id

    def _file(self, name: str) -> Path:
        return self.path / name

    @property
    def pid(self) -> int | None:
        try:
            return int(self._file("pid").read_text())
        except (OSError, ValueError):
            return None

    @property
    def exit_code(self) -> int | None:
        try:
            return int(self._file("exit").read_text())
        except (OSError, ValueError):
            return None

    @property
    def state(self) -> str:
        if self._file("cancelled").exists():
            return CANCELLED
        code = self.exit_code
        if code is not None:
            return DONE if code == 0 and (self.run().result or {}).get("status") == "SUCCESS" else FAILED
        pid = self.pid
        if pid is None:
            return RUNNING if time.time() - self.meta.created < STARTUP_GRACE else LOST
        return RUNNING if _alive(pid) else LOST

    @property
    def finished(self) -> bool:
        return self.state != RUNNING

    def run(self) -> Run:
        """The run folded from events.jsonl, read incrementally (only whole lines)."""
        f = self._file("events.jsonl")
        if f.exists() and f.stat().st_size > self._offset:
            with open(f, "rb") as fh:
                fh.seek(self._offset)
                data = fh.read()
            end = data.rfind(b"\n") + 1
            for line in data[:end].splitlines():
                try:
                    fold(self._run, json.loads(line))
                except ValueError:
                    continue
            self._offset += end
        return self._run

    @property
    def conversation(self) -> str | None:
        return self.run().conversation or self.meta.conversation

    @property
    def request(self) -> str:
        return self._file("request.md").read_text()

    @property
    def stderr(self) -> str:
        f = self._file("stderr.log")
        return f.read_text(errors="replace") if f.exists() else ""

    @property
    def seconds(self) -> float:
        end = self._file("exit").stat().st_mtime if self._file("exit").exists() else time.time()
        return max(0.0, end - self.meta.created)

    def rules_read(self) -> dict[str, bool]:
        return prompt.rules_read(prompt.rule_files(self.meta.dir), self.meta.dir, self.run())


class Store:
    def __init__(self, root: Path | None = None):
        self.root = (root or config.state_dir()) / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, Job] = {}   # Job objects keep their read position in events.jsonl

    def start(self, request: str, *, model: str, d: str, ask: bool = False, follow: Job | None = None) -> Job:
        """Write the job and launch its runner. A follow-up continues the earlier job's conversation."""
        if not request.strip():
            raise ValueError("empty request")
        d = str(Path(d).resolve())
        if not Path(d).is_dir():
            raise ValueError(f"{d} is not a directory")
        conversation = follow.conversation if follow else None
        if follow and not conversation:
            raise ValueError(f"job {follow.id} has no conversation id yet")
        jid = time.strftime("%Y%m%d-%H%M%S-") + os.urandom(2).hex()
        path = self.root / jid
        cfg = config.load()
        path.mkdir(mode=0o700)
        meta = Meta(id=jid, title=prompt.title_of(request), ask=ask, model=model, dir=d,
                    project=str(prompt.project_of(d)), created=time.time(), conversation=conversation,
                    parent=follow.id if follow else None, full_access=cfg.full_access)
        (path / "request.md").write_text(request)
        (path / "prompt.md").write_text(prompt.build(request, ask, d, cfg.notes, cfg.full_access))
        _write_atomic(path / "meta.json", json.dumps(asdict(meta), indent=1))
        # sh backgrounds the runner and exits, so the runner is never our child (no zombie that looks alive)
        subprocess.run(["sh", "-c", '"$0" -m agyw.runner "$1" </dev/null >/dev/null 2>&1 &', sys.executable,
                        str(path)], check=True)
        self._jobs[jid] = Job(path)
        return self._jobs[jid]

    def get(self, ref: str) -> Job:
        """By id or unique id prefix (the random suffix alone works too)."""
        hits = [p for p in self.root.iterdir() if p.name == ref or p.name.startswith(ref) or p.name.endswith(ref)]
        if len(hits) != 1:
            raise KeyError(f"{len(hits)} jobs match {ref!r}")
        p = hits[0]
        if p.name not in self._jobs:
            self._jobs[p.name] = Job(p)
        return self._jobs[p.name]

    def list(self, project: str | None = None) -> list[Job]:
        """Newest first; only jobs whose project is `project` when given."""
        jobs = []
        for p in sorted(self.root.iterdir(), reverse=True):
            j = self._jobs.get(p.name)
            if j is None and (p / "meta.json").exists():
                j = self._jobs[p.name] = Job(p)
            if j is not None and (project is None or j.meta.project == project):
                jobs.append(j)
        return jobs

    def cancel(self, job: Job) -> None:
        if job.finished:
            return
        (job.path / "cancelled").write_text(str(time.time()))
        if job.pid:
            try:
                os.killpg(job.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def wait(self, job: Job, timeout: float | None = None, poll: float = 1.0) -> bool:
        """True once the job is finished; False on timeout."""
        end = None if timeout is None else time.time() + timeout
        while not job.finished:
            if end is not None and time.time() >= end:
                return False
            time.sleep(poll)
        return True


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


# re-exported for callers that only import the store
check_model = agy.check_model
