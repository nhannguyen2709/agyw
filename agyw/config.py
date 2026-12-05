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


def agy_bin() -> str:
    return os.environ.get("AGYW_AGY") or shutil.which("agy") or str(Path.home() / ".local/bin/agy")


@dataclass(frozen=True)
class Config:
    model: str = DEFAULT_MODEL   # used when a run names no model
    notes: str = ""              # extra lines added to the notes every prompt starts with


def load() -> Config:
    f = config_file()
    if not f.exists():
        return Config()
    data = tomllib.loads(f.read_text())
    return Config(model=data.get("model", DEFAULT_MODEL), notes=data.get("notes", ""))
