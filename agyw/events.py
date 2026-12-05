"""Fold agy's stream-json events (`--output-format stream-json`) into a view of one run.

Events seen with agy 1.5.25: `init` (conversation id, model, cwd), `step_update` (one step by index: user input,
agent response with `text_delta`s, or a tool call with its parameters and output; ACTIVE then DONE) and `result`
(status, the full response, usage). Unknown events are kept in `other`, never an error.
"""
from __future__ import annotations

from dataclasses import dataclass, field

KINDS = {"user_input": "user", "agent_response": "agent", "tool": "tool"}


@dataclass
class Step:
    index: int
    kind: str = "agent"
    state: str = "ACTIVE"
    tool: str | None = None
    params: dict = field(default_factory=dict)
    output: str = ""
    text: str = ""
    seconds: float | None = None


@dataclass
class Run:
    conversation: str | None = None
    model: str | None = None
    steps: dict[int, Step] = field(default_factory=dict)
    result: dict | None = None
    other: list[dict] = field(default_factory=list)
    events: int = 0

    @property
    def answer(self) -> str:
        if self.result is not None:
            return self.result.get("response") or ""
        agent = [s for s in self.steps.values() if s.kind == "agent" and s.text]
        return agent[-1].text if agent else ""

    @property
    def tokens(self) -> dict:
        return (self.result or {}).get("usage") or {}

    def current(self) -> Step | None:
        active = [s for s in self.steps.values() if s.state != "DONE"]
        return active[-1] if active else None


def fold(run: Run, event: dict) -> None:
    run.events += 1
    kind = event.get("event")
    if kind == "init":
        run.conversation = event.get("conversation_id") or run.conversation
        run.model = (event.get("init") or {}).get("model") or run.model
    elif kind == "step_update":
        u = event.get("step_update") or {}
        run.conversation = u.get("conversation_id") or run.conversation
        i = int(u.get("step_index", len(run.steps)))
        s = run.steps.setdefault(i, Step(index=i))
        s.kind = KINDS.get(u.get("step_type"), u.get("step_type") or s.kind)
        s.state = u.get("state", s.state)
        info = u.get("tool_info") or {}
        s.tool = u.get("tool_name") or info.get("name") or s.tool
        s.params = info.get("parameters") or s.params
        s.output = info.get("output", s.output)
        s.text += u.get("text_delta", "")
        s.seconds = u.get("duration_seconds", s.seconds)
    elif kind == "result":
        run.result = event.get("result") or {}
        run.conversation = run.result.get("conversation_id") or run.conversation
    else:
        run.other.append(event)


def summary(step: Step, width: int = 160) -> str:
    """One line: what the step did."""
    if step.kind == "tool":
        p = step.params
        what = p.get("CommandLine") or p.get("Path") or p.get("Query") or p.get("Url") or ""
        if not what and p:
            what = ", ".join(f"{k}={v}" for k, v in p.items())
        return f"{step.tool} {what}"[:width]
    text = " ".join(step.text.split())
    return (step.kind + ": " + text)[:width] if text else step.kind
