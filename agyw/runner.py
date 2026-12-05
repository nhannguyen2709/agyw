"""One job's process: runs agy with the job's prompt and owns pid, events.jsonl, stderr.log and exit.

`python -m agyw.runner JOBDIR`, started detached by Store.start. It leads its own session, so Store.cancel stops it
and agy together with one killpg.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from agyw import agy


def main(path: Path) -> int:
    os.setsid()
    meta = json.loads((path / "meta.json").read_text())
    (path / "pid").write_text(str(os.getpid()))
    with open(path / "events.jsonl", "ab") as out, open(path / "stderr.log", "ab") as err:
        try:
            argv = agy.run_argv(meta["model"], meta["ask"], meta.get("conversation"), (path / "prompt.md").read_text(),
                                bool(meta.get("full_access")))
            child = subprocess.Popen(argv, cwd=meta["dir"], stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        except OSError as e:
            err.write(f"agyw: could not start agy: {e}\n".encode())
            code = 127
        else:
            signal.signal(signal.SIGTERM, lambda *_: child.terminate())
            code = child.wait()
    tmp = path / "exit.tmp"
    tmp.write_text(str(code))
    os.replace(tmp, path / "exit")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
