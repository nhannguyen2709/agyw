"""The one place that knows agy's command line: argv for a run, its model list and its quota."""
from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass

from agyw import config

MODELS_TTL = 600  # seconds; `agy models` makes a network call


def run_argv(model: str, ask: bool, conversation: str | None, prompt: str, full_access: bool = False) -> list[str]:
    """Headless, streaming one JSON event per line on stdout. Without full access agy applies its own permission
    rules, and nobody is there to approve a request; with it, agy skips every permission check."""
    argv = [config.agy_bin(), "--model", model, "--mode", "plan" if ask else "accept-edits",
            *(["--dangerously-skip-permissions"] if full_access else []),
            "--output-format", "stream-json", "--print-timeout", "0"]
    if conversation:
        argv += ["--conversation", conversation]
    return argv + ["--print=" + prompt]


def resume_argv(conversation: str) -> list[str]:
    """agy's own interactive session on a conversation."""
    return [config.agy_bin(), "--conversation", conversation]


def models(refresh: bool = False) -> list[tuple[str, str]]:
    """[(id, label)] as `agy models` lists them, cached for MODELS_TTL seconds."""
    cache = config.state_dir() / "models.json"
    if not refresh and cache.exists() and time.time() - cache.stat().st_mtime < MODELS_TTL:
        return [tuple(m) for m in json.loads(cache.read_text())]
    out = subprocess.run([config.agy_bin(), "models"], capture_output=True, text=True, timeout=120).stdout
    found = [tuple((line.split("\t") + [""])[:2]) for line in out.splitlines() if "\t" in line]
    if found:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(found))
    return found


class UnknownModel(ValueError):
    pass


def check_model(model: str) -> None:
    ids = [m for m, _ in models()]
    if model not in ids:
        ids = [m for m, _ in models(refresh=True)]
    if model not in ids:
        raise UnknownModel(f"{model} is not listed by `agy models`; listed: {' '.join(ids)}")


@dataclass(frozen=True)
class Quota:
    group: str
    window: str
    remaining: str
    resets: str


def usage() -> list[Quota]:
    r = subprocess.run([config.agy_bin(), "usage", "--output-format", "json"], capture_output=True, text=True,
                       timeout=60)
    try:
        text = json.loads(r.stdout).get("response", "")
    except ValueError:
        return []
    rows = [line.split("\t") for line in text.splitlines()]
    return [Quota(*row[:4]) for row in rows if len(row) >= 4 and not row[3].startswith("1970")]
