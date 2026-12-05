"""agyw: run Gemini (or any model `agy models` lists) through Google's Antigravity CLI as background jobs.

  agyw run [REQUEST | -] [--ask] [--model M] [--dir D] [--follow-up JOB] [--wait]
  agyw wait JOB [--timeout S]     block until the job ends, then print it (exit 0 done, 1 failed, 3 timeout)
  agyw show JOB [--steps]         header, the answer, the dir's git status
  agyw log JOB [-f]               one line per step (tool calls, answers), live with -f
  agyw list [--all] [-n N]        this project's jobs (the git root of the current directory), or all
  agyw cancel JOB | models | usage
  agyw ui [--all]                 the terminal UI

The model works unrestricted (shell, files, network, GPUs) in --dir (default: the current directory). Every prompt
starts with notes: read the project's AGENTS.md / CLAUDE.md / GEMINI.md first, check GPUs before using them, log long
jobs to files. Jobs live in ~/.local/state/agyw/jobs/; each run is also an agy conversation you can open with
`agy --conversation ID`. Defaults: ~/.config/agyw/config.toml (model = "...", notes = "...").
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import time

from agyw import agy, config, render
from agyw.events import summary
from agyw.config import AgyNotFound
from agyw.store import DONE, Store, check_model
from agyw.prompt import project_of


def _store() -> Store:
    return Store()


def cmd_run(a) -> int:
    request = sys.stdin.read() if a.request in (None, "-") else a.request
    s = _store()
    follow = s.get(a.follow_up) if a.follow_up else None
    model = a.model or (follow.meta.model if follow else config.load().model)
    d = a.dir or (follow.meta.dir if follow else os.getcwd())
    check_model(model)
    job = s.start(request, model=model, d=d, ask=a.ask, follow=follow)
    print(f"job {job.id}  {model}  {'ask' if a.ask else 'work'}  {job.meta.dir}")
    if not a.wait:
        print(f"wait: agyw wait {job.id}    watch: agyw log {job.id} -f    or: agyw ui")
        return 0
    s.wait(job)
    print(render.full(job))
    return 0 if job.state == DONE else 1


def cmd_wait(a) -> int:
    s = _store()
    job = s.get(a.job)
    if not s.wait(job, a.timeout):
        print(render.header(job))
        return 3
    print(render.full(job))
    return 0 if job.state == DONE else 1


def cmd_show(a) -> int:
    job = _store().get(a.job)
    print(render.steps(job) if a.steps else render.full(job))
    return 0


def cmd_log(a) -> int:
    job = _store().get(a.job)
    printed: set[int] = set()   # steps printed once they are DONE
    while True:
        finished = job.finished
        for st in sorted(job.run().steps.values(), key=lambda s: s.index):
            if st.index in printed or st.state != "DONE" or st.kind == "user":
                continue
            printed.add(st.index)
            if st.kind == "tool":
                out = st.output.strip().splitlines()
                more = f"\n      ... {len(out) - 8} more lines" if len(out) > 8 else ""
                print(f"{st.index:3d}  {summary(st, 200)}" + "".join(f"\n      {l}" for l in out[:8]) + more)
            elif st.text.strip():
                print(f"{st.index:3d}  agent:\n{st.text.strip()}")
        sys.stdout.flush()
        if not a.follow or finished:
            if a.follow:
                print(f"--- {job.state}")
            return 0
        time.sleep(1)


def cmd_list(a) -> int:
    jobs = _store().list(None if a.all else str(project_of(os.getcwd())))
    for job in jobs[: a.n]:
        print(render.row(job))
    if not jobs:
        print("no jobs" + ("" if a.all else " for this project (--all for every project)"))
    return 0


def cmd_cancel(a) -> int:
    s = _store()
    job = s.get(a.job)
    s.cancel(job)
    print(f"{job.id} {job.state}")
    return 0


def cmd_models(a) -> int:
    for mid, label in agy.models(refresh=True):
        print(f"{mid}\t{label}")
    return 0


def cmd_usage(a) -> int:
    for q in agy.usage():
        print(f"{q.group}\t{q.window}\t{q.remaining}\tresets {q.resets}")
    return 0


def cmd_ui(a) -> int:
    from agyw.tui import AgywApp   # textual loads only for the UI
    AgywApp(all_projects=a.all).run()
    return 0


def main(argv: list[str] | None = None) -> None:
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    ap = argparse.ArgumentParser(prog="agyw", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="start a job")
    r.add_argument("request", nargs="?", help="the request, or - (default) for stdin")
    r.add_argument("--ask", action="store_true", help="agy plan mode: an answer, no file changes")
    r.add_argument("--model", help=f"any id `agy models` lists (default from config, else {config.DEFAULT_MODEL})")
    r.add_argument("--dir", help="working directory (default: cwd, or the followed job's)")
    r.add_argument("--follow-up", metavar="JOB", help="continue JOB's conversation (its model and dir by default)")
    r.add_argument("--wait", action="store_true", help="block until it ends and print the result")
    r.set_defaults(fn=cmd_run)
    w = sub.add_parser("wait")
    w.add_argument("job")
    w.add_argument("--timeout", type=float)
    w.set_defaults(fn=cmd_wait)
    s = sub.add_parser("show")
    s.add_argument("job")
    s.add_argument("--steps", action="store_true")
    s.set_defaults(fn=cmd_show)
    lg = sub.add_parser("log")
    lg.add_argument("job")
    lg.add_argument("-f", "--follow", action="store_true")
    lg.set_defaults(fn=cmd_log)
    ls = sub.add_parser("list")
    ls.add_argument("--all", action="store_true")
    ls.add_argument("-n", type=int, default=30)
    ls.set_defaults(fn=cmd_list)
    c = sub.add_parser("cancel")
    c.add_argument("job")
    c.set_defaults(fn=cmd_cancel)
    sub.add_parser("models").set_defaults(fn=cmd_models)
    sub.add_parser("usage").set_defaults(fn=cmd_usage)
    u = sub.add_parser("ui")
    u.add_argument("--all", action="store_true", help="start with every project's jobs")
    u.set_defaults(fn=cmd_ui)
    a = ap.parse_args(argv)
    try:
        sys.exit(a.fn(a))
    except (KeyError, ValueError, AgyNotFound) as e:
        print(f"agyw: {e.args[0] if e.args else e}", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
