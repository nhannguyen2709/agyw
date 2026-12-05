import json
import os
import subprocess
import sys
import time

import pytest

from agyw import agy, prompt, store
from agyw.events import Run, fold
from agyw.store import Store


def test_run_to_done_with_rules(env):
    s = Store()
    a = env["alpha"]
    job = s.start(f"Check things\nREAD {a / 'AGENTS.md'}\nREAD CLAUDE.md", model="gemini-4-neon-high", d=str(a))
    assert s.wait(job, timeout=30)
    assert job.state == store.DONE
    run = job.run()
    assert run.answer.startswith("echo: Check things")
    assert job.conversation and run.tokens["input_tokens"] == 10
    p = (job.path / "prompt.md").read_text()
    assert p.startswith("[agyw] Check things\n")
    assert str(a / "AGENTS.md") in p and "RULES-READ" in p
    assert job.rules_read() == {str(a / "AGENTS.md"): True, str(a / "CLAUDE.md"): True}
    assert job.meta.project == str(a)


def test_no_rule_files_no_rules_note(env):
    p = prompt.build("hello", ask=True, d=env["beta"])
    assert "RULES-READ" not in p and "rule files" not in p and "not changes to files" in p


def test_follow_up_continues_the_conversation(env):
    s = Store()
    first = s.start("one", model="gemini-4-carbon-low", d=str(env["beta"]))
    s.wait(first, timeout=30)
    second = s.start("two", model=first.meta.model, d=first.meta.dir, follow=first)
    s.wait(second, timeout=30)
    assert second.state == store.DONE
    assert second.conversation == first.conversation
    assert second.meta.parent == first.id
    assert f"conversation: {first.conversation}" in second.run().answer


def test_cancel_stops_runner_and_agy(env):
    s = Store()
    job = s.start("SLEEP 60", model="gemini-4-neon-high", d=str(env["beta"]))
    deadline = time.time() + 15
    while job.pid is None and time.time() < deadline:
        time.sleep(0.1)
    while not job.run().steps and time.time() < deadline:
        time.sleep(0.1)
    assert job.state == store.RUNNING and job.run().current() is not None
    pid = job.pid
    s.cancel(job)
    assert s.wait(job, timeout=15)
    assert job.state == store.CANCELLED
    time.sleep(0.5)
    with pytest.raises(ProcessLookupError):
        os.killpg(pid, 0)


def test_failure_is_failed_with_stderr(env):
    s = Store()
    job = s.start("FAIL please", model="gemini-4-neon-high", d=str(env["beta"]))
    s.wait(job, timeout=30)
    assert job.state == store.FAILED and job.exit_code == 1 and "boom" in job.stderr


def test_list_filters_by_project_and_get_by_suffix(env):
    s = Store()
    ja = s.start("in alpha", model="gemini-4-neon-high", d=str(env["alpha"]))
    jb = s.start("in beta", model="gemini-4-neon-high", d=str(env["beta"]))
    for j in (ja, jb):
        s.wait(j, timeout=30)
    assert [j.id for j in s.list(str(env["alpha"]))] == [ja.id]
    assert {j.id for j in s.list()} == {ja.id, jb.id}
    assert s.get(jb.id[-4:]).id == jb.id


def test_unknown_model_is_refused(env):
    agy.check_model("gemini-4-neon-high")
    with pytest.raises(agy.UnknownModel):
        agy.check_model("gemini-4-neon-ultra")


def test_usage_drops_unused_groups(env):
    q = agy.usage()
    assert [(x.window, x.remaining) for x in q] == [("Weekly Limit Remaining", "97%"),
                                                  ("Five Hour Limit Remaining", "93%")]


def test_partial_last_line_waits_for_the_rest(env, tmp_path):
    s = Store()
    job = s.start("x", model="gemini-4-neon-high", d=str(env["beta"]))
    s.wait(job, timeout=30)
    # a fresh Job reading a file whose last line is still being written
    ev = job.path / "events.jsonl"
    whole = ev.read_bytes()
    ev.write_bytes(whole[:-20])
    fresh = store.Job(job.path)
    assert fresh.run().result is None
    ev.write_bytes(whole)
    assert fresh.run().result["status"] == "SUCCESS"


def test_fold_accumulates_deltas_and_ignores_unknown_events():
    r = Run()
    for e in ({"event": "step_update", "step_update": {"step_index": 2, "step_type": "agent_response",
                                                       "text_delta": "hel"}},
              {"event": "step_update", "step_update": {"step_index": 2, "state": "DONE", "text_delta": "lo"}},
              {"event": "something_new", "x": 1}):
        fold(r, e)
    assert r.answer == "hello" and r.steps[2].state == "DONE" and len(r.other) == 1


def test_cli_run_wait_show_list(env):
    agyw = [sys.executable, "-m", "agyw.cli"]
    out = subprocess.run(agyw + ["run", "--wait", "--model", "gemini-4-carbon-low", "hi there"], cwd=env["alpha"],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert "echo: hi there" in out.stdout and "rule files read" in out.stdout
    jid = out.stdout.split()[1]
    ls = subprocess.run(agyw + ["list"], cwd=env["alpha"], capture_output=True, text=True)
    assert jid in ls.stdout
    ls_beta = subprocess.run(agyw + ["list"], cwd=env["beta"], capture_output=True, text=True)
    assert jid not in ls_beta.stdout
    bad = subprocess.run(agyw + ["run", "--model", "nope", "x"], cwd=env["beta"], capture_output=True, text=True)
    assert bad.returncode == 2 and "not listed" in bad.stderr


def test_full_access_is_off_unless_configured(env):
    s = Store()
    job = s.start("default access", model="gemini-4-neon-high", d=str(env["beta"]))
    s.wait(job, timeout=30)
    assert job.meta.full_access is False and "full access: no" in job.run().answer
    assert "under agy's permission rules" in (job.path / "prompt.md").read_text()
    cfg = env["home"].parent / "config" / "agyw"
    cfg.mkdir(parents=True)
    (cfg / "config.toml").write_text("full_access = true\n")
    job = s.start("full access", model="gemini-4-neon-high", d=str(env["beta"]))
    s.wait(job, timeout=30)
    assert job.meta.full_access is True and "full access: yes" in job.run().answer
    assert "full access to this machine" in (job.path / "prompt.md").read_text()
    (cfg / "config.toml").write_text('full_access = "yes"\n')
    with pytest.raises(ValueError, match="true or false"):
        s.start("bad config", model="gemini-4-neon-high", d=str(env["beta"]))


def test_missing_agy_is_one_clear_line(env, tmp_path):
    agyw = [sys.executable, "-m", "agyw.cli"]
    child = {**os.environ, "AGYW_AGY": "", "PATH": os.path.dirname(sys.executable), "HOME": str(tmp_path)}
    for args in (["models"], ["run", "x"]):
        out = subprocess.run(agyw + args, cwd=env["beta"], capture_output=True, text=True, env=child)
        assert out.returncode == 2 and out.stderr.startswith("agyw: agy (Google's Antigravity CLI) is not installed")
        assert "Traceback" not in out.stderr


def test_worktrees_count_as_their_repository(env, tmp_path):
    a = env["alpha"]
    subprocess.run(["git", "-C", str(a), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty",
                    "-m", "init"], check=True)
    wt = tmp_path / "alpha-wt"
    subprocess.run(["git", "-C", str(a), "worktree", "add", "-q", str(wt)], check=True)
    (wt / "AGENTS.md").write_text("worktree rules\n")
    assert prompt.project_of(wt) == a and prompt.project_root(wt) == wt
    assert prompt.rule_files(wt)[0] == wt / "AGENTS.md"
    s = Store()
    job = s.start("from the worktree", model="gemini-4-neon-high", d=str(wt))
    s.wait(job, timeout=30)
    assert job.meta.project == str(a) and [j.id for j in s.list(str(a))] == [job.id]
