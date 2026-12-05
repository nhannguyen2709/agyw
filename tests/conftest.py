import os
import stat
import subprocess
from pathlib import Path

import pytest

FAKE = Path(__file__).with_name("fake_agy.py")


@pytest.fixture
def env(tmp_path, monkeypatch):
    """An isolated agyw home, the fake agy, and two git projects (one with rule files)."""
    FAKE.chmod(FAKE.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("AGYW_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("AGYW_AGY", str(FAKE))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    projects = []
    for name in ("alpha", "beta"):
        p = tmp_path / name
        p.mkdir()
        subprocess.run(["git", "init", "-q", str(p)], check=True)
        projects.append(p)
    (projects[0] / "AGENTS.md").write_text("rules\n")
    (projects[0] / "CLAUDE.md").write_text("@AGENTS.md\n")
    return {"home": tmp_path / "home", "alpha": projects[0], "beta": projects[1]}
