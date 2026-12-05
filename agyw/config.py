"""Where agyw keeps its state and how it finds agy. Everything per-user; nothing per-project."""
from __future__ import annotations

import os
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MODEL = "gemini-4-neon-high"


def state_dir() -> Path:
    if os.environ.get("AGYW_HOME"):
        return Path(os.environ["AGYW_HOME"])
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "agyw"


def config_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "agyw" / "config.toml"


class AgyNotFound(FileNotFoundError):
    """agy is not where agyw looks: AGYW_AGY, else `agy` on PATH, else ~/.local/bin/agy."""


def agy_bin() -> str:
    if p := os.environ.get("AGYW_AGY"):
        if os.access(p, os.X_OK):
            return p
        raise AgyNotFound(f"AGYW_AGY={p} is not an executable file")
    p = shutil.which("agy") or str(Path.home() / ".local/bin/agy")
    if os.access(p, os.X_OK):
        return p
    raise AgyNotFound("agy (Google's Antigravity CLI) is not installed here: install it and sign in, "
                      "or set AGYW_AGY to its path")


@dataclass(frozen=True)
class Config:
    model: str = DEFAULT_MODEL   # used when a run names no model
    notes: str = ""              # extra lines added to the notes every prompt starts with
    full_access: bool = False    # run agy with --dangerously-skip-permissions: no approvals, no limits


def load() -> Config:
    f = config_file()
    if not f.exists():
        return Config()
    data = tomllib.loads(f.read_text())
    full_access = data.get("full_access", False)
    if not isinstance(full_access, bool):
        raise ValueError(f"{f}: full_access must be true or false")
    return Config(model=data.get("model", DEFAULT_MODEL), notes=data.get("notes", ""), full_access=full_access)
