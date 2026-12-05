"""The terminal UI: every job (this project's or all), its live steps and its answer; start, follow up, cancel."""
from __future__ import annotations

import os
import re
import subprocess
import time

from rich.markdown import Markdown as RichMarkdown
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (Button, DataTable, Footer, Header, Input, Label, Markdown, RichLog, Select, Static,
                             TabbedContent, TabPane, TextArea)

from agyw import agy, config, render, store
from agyw.events import summary
from agyw.prompt import project_of
from agyw.store import Job, Store

STATE_STYLE = {store.RUNNING: ("● running", "yellow"), store.DONE: ("✓ done", "green"),
               store.FAILED: ("✗ failed", "red"), store.CANCELLED: ("■ cancelled", "bright_black"),
               store.LOST: ("? lost", "red")}
EMPTY = "No jobs here yet. Press **n** to start one, or **a** to see every project's jobs."


TITLE_WIDTH = 44
FILE_LINK = re.compile(r"\[([^\]]+)\]\(file://[^)]*\)")


def short_model(model: str) -> str:
    return model.removeprefix("gemini-4-").removeprefix("gemini-")


def short_age(seconds: float) -> str:
    s = int(seconds)
    return f"{s}s" if s < 60 else f"{s // 60}m" if s < 3600 else f"{s // 3600}h" if s < 86400 else f"{s // 86400}d"


def clip(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def for_display(markdown: str) -> str:
    """agy answers link files as [name](file:///path); markdown-it drops the file: scheme, so show the name as code."""
    return FILE_LINK.sub(lambda m: "`" + m.group(1).strip("`") + "`", markdown)


class StartScreen(ModalScreen[dict | None]):
    """A new job, or a follow-up in an earlier job's conversation (model and directory fixed)."""
    BINDINGS = [Binding("escape", "close", "Cancel"), Binding("ctrl+s", "submit", "Start", priority=True)]

    def __init__(self, models: list[tuple[str, str]], model: str, d: str, follow: Job | None = None):
        super().__init__()
        ids = [m for m, _ in models]
        self.models = models if model in ids else [(model, "")] + models
        self.model, self.d, self.follow = model, d, follow

    def compose(self) -> ComposeResult:
        title = f"Follow up: {self.follow.meta.title}" if self.follow else "New job"
        with Vertical(id="dialog"):
            yield Label(title, id="dialog-title")
            yield TextArea(id="request-input", soft_wrap=True, show_line_numbers=False)
            with Horizontal(id="opts"):
                yield Select([(f"{label or mid}  ({mid})" if label else mid, mid) for mid, label in self.models],
                             value=self.model, allow_blank=False, id="model", disabled=bool(self.follow))
                yield Select([("work: edit, run, use GPUs", "work"), ("ask: answer only", "ask")],
                             value="ask" if self.follow and self.follow.meta.ask else "work", allow_blank=False,
                             id="mode")
            yield Input(value=self.d, id="dir", placeholder="working directory", disabled=bool(self.follow))
            with Horizontal(id="buttons"):
                yield Button("Start  ctrl+s", variant="primary", id="start")
                yield Button("Cancel  esc", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#request-input", TextArea).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.action_submit() if event.button.id == "start" else self.action_close()

    def action_close(self) -> None:
        self.dismiss(None)

    def action_submit(self) -> None:
        text = self.query_one("#request-input", TextArea).text
        if not text.strip():
            self.notify("Write a request first.", severity="warning")
            return
        self.dismiss({"request": text, "model": self.query_one("#model", Select).value,
                      "ask": self.query_one("#mode", Select).value == "ask",
                      "dir": self.query_one("#dir", Input).value.strip() or self.d})


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [Binding("y", "yes", "Yes"), Binding("n,escape", "no", "No")]

    def __init__(self, question: str):
        super().__init__()
        self.question = question

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self.question)
            with Horizontal(id="buttons"):
                yield Button("Yes  y", variant="error", id="yes")
                yield Button("No  n", id="no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class AgywApp(App):
    TITLE = "agyw"
    CSS = """
    #left { width: 46%; }
    #scope { height: 1; padding: 0 1; color: $text-muted; }
    #jobs { height: 1fr; }
    #tabs { width: 1fr; }
    #steps { height: 1fr; }
    #now { height: auto; max-height: 3; padding: 0 1; color: $warning; }
    #answer-scroll, #request-scroll, #info-scroll { padding: 0 1; }
    StartScreen, ConfirmScreen { align: center middle; }
    #dialog { width: 90%; max-width: 130; height: auto; max-height: 90%; border: thick $primary; background: $surface;
              padding: 1 2; }
    #dialog-title { text-style: bold; margin-bottom: 1; }
    #request-input { height: 14; }
    #opts { height: auto; margin-top: 1; }
    #opts Select { width: 1fr; }
    #dir { margin-top: 1; }
    #buttons { height: auto; margin-top: 1; align-horizontal: right; }
    #buttons Button { margin-left: 2; }
    """
    BINDINGS = [Binding("n", "new", "New job"), Binding("f", "follow", "Follow up"), Binding("x", "cancel", "Cancel job"),
                Binding("o", "open", "Open in agy"), Binding("y", "copy", "Copy answer"),
                Binding("a", "toggle_all", "This project / all"),
                Binding("1", "tab('t-answer')", "Answer"), Binding("2", "tab('t-steps')", "Steps"),
                Binding("3", "tab('t-request')", "Request"), Binding("4", "tab('t-info')", "Info"),
                Binding("q", "quit", "Quit")]

    def __init__(self, all_projects: bool = False, root=None, cwd: str | None = None):
        super().__init__()
        self.store = Store(root)
        self.cwd = cwd or os.getcwd()
        self.project = str(project_of(self.cwd))
        self.all = all_projects
        self.models: list[tuple[str, str]] = []
        self.selected: str | None = None
        self._ids: list[str] | None = None
        self._cols: list[tuple[str, str]] | None = None
        self._title_w = 0
        self._cells: dict[str, tuple] = {}
        self._jobs: dict[str, Job] = {}
        self._shown: dict[str, object] = {}
        self._printed: set[int] = set()

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            with Vertical(id="left"):
                yield Static(id="scope")
                yield DataTable(id="jobs", cursor_type="row", zebra_stripes=True)
            with TabbedContent(id="tabs"):
                with TabPane("Answer", id="t-answer"):
                    with VerticalScroll(id="answer-scroll"):
                        yield Markdown(EMPTY, id="answer")
                with TabPane("Steps", id="t-steps"):
                    yield RichLog(id="steps", wrap=True, markup=False, highlight=False)
                    yield Static(id="now")
                with TabPane("Request", id="t-request"):
                    with VerticalScroll(id="request-scroll"):
                        yield Static(id="request")
                with TabPane("Info", id="t-info"):
                    with VerticalScroll(id="info-scroll"):
                        yield Static(id="info")
        yield Footer()

    async def on_mount(self) -> None:
        self._scope()
        await self.tick()
        self.set_interval(1.0, self.tick)
        self.load_models()
        self.load_quota()
        self.set_interval(300, self.load_quota)

    # background loads ------------------------------------------------------------------------------------------
    @work(thread=True, exclusive=True, group="models")
    def load_models(self) -> None:
        try:
            self.models = agy.models()
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.notify, f"agy models failed: {e}", severity="warning")

    @work(thread=True, exclusive=True, group="quota")
    def load_quota(self) -> None:
        try:
            q = agy.usage()
        except Exception:  # noqa: BLE001
            return
        gem = [x for x in q if x.group.lower().startswith("gemini")]
        parts = [f"{'5 h' if 'five' in x.window.lower() else 'week'} {x.remaining}" for x in gem]
        if parts:
            self.call_from_thread(setattr, self, "sub_title", "Gemini quota left: " + " · ".join(parts))

    # the job list ----------------------------------------------------------------------------------------------
    def _scope(self) -> None:
        text = ("All projects  (a: this project)" if self.all
                else f"This project: {os.path.basename(self.project)}  (a: all projects)")
        self.query_one("#scope", Static).update(text)

    def _columns(self) -> list[tuple[str, str]]:
        """The project column only when the list spans projects."""
        cols = [("state", ""), ("title", "Title"), ("model", "Model")]
        return cols + ([("project", "Project")] if self.all else []) + [("age", "Age")]

    def _row(self, job: Job) -> tuple:
        label, style = STATE_STYLE.get(job.state, (job.state, ""))
        when = render.duration(job.seconds) if job.state == store.RUNNING else short_age(time.time() - job.meta.created)
        cells = [Text(label, style=style), job.meta.title, short_model(job.meta.model)]
        if self.all:
            cells.append(clip(os.path.basename(job.meta.project), 16))
        return tuple(cells + [when])

    @staticmethod
    def _title_width(table: DataTable, cols: list[tuple[str, str]], rows: list[tuple]) -> int:
        """What is left of the table's width for the title once the other columns fit (each pads 1 a side; 2 for
        the scrollbar), so Model and Age stay visible in a narrow pane; TITLE_WIDTH before the first layout."""
        if table.size.width <= 0:
            return TITLE_WIDTH
        others = sum(max([len(label)] + [Text(str(r[i])).cell_len for r in rows])
                     for i, (key, label) in enumerate(cols) if key != "title")
        return max(12, table.size.width - others - 2 * len(cols) - 2)

    def refresh_jobs(self) -> None:
        jobs = self.store.list(None if self.all else self.project)
        self._jobs = {j.id: j for j in jobs}
        table = self.query_one(DataTable)
        cols = self._columns()
        rows = [(j.id, self._row(j)) for j in jobs]
        width = self._title_width(table, cols, [cells for _, cells in rows])
        rows = [(jid, cells[:1] + (clip(cells[1], width),) + cells[2:]) for jid, cells in rows]
        if cols != self._cols or width != self._title_w:
            table.clear(columns=True)
            for key, label in cols:
                table.add_column(label, key=key)
            self._cols, self._title_w, self._ids = cols, width, None
        ids = [jid for jid, _ in rows]
        if ids != self._ids:
            keep = self.selected
            table.clear()
            for jid, cells in rows:
                table.add_row(*cells, key=jid)
            self._ids, self._cells = ids, dict(rows)
            if keep in ids:
                table.move_cursor(row=ids.index(keep))
            else:
                self.selected = ids[0] if ids else None
            return
        for jid, cells in rows:
            old = self._cells.get(jid)
            if old != cells:
                for (key, _), new, prev in zip(self._cols, cells, old or (None,) * len(cells)):
                    if new != prev:
                        table.update_cell(jid, key, new)
                self._cells[jid] = cells

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is not None and event.row_key.value != self.selected:
            self.selected = event.row_key.value
            self.call_later(self.refresh_detail)

    # the detail tabs -------------------------------------------------------------------------------------------
    def current(self) -> Job | None:
        return self._jobs.get(self.selected) if self.selected else None

    async def tick(self) -> None:
        self.refresh_jobs()
        await self.refresh_detail()

    async def refresh_detail(self) -> None:
        job = self.current()
        steps = self.query_one("#steps", RichLog)
        if job is None:
            if self._shown.get("job") is not None or "answer" not in self._shown:
                self._shown = {"job": None, "answer": EMPTY}
                await self.query_one("#answer", Markdown).update(EMPTY)
                steps.clear()
                self._printed = set()
                for w in ("#request", "#info", "#now"):
                    self.query_one(w, Static).update("")
            return
        run, state = job.run(), job.state
        if self._shown.get("job") != job.id:
            self._shown = {"job": job.id}
            steps.clear()
            self._printed = set()
            self.query_one("#request", Static).update(Text(job.request))
        answer = run.answer or (f"_{state}_" if job.finished else "_Working… the answer appears here when the model "
                                                                    "replies. The Steps tab shows what it is doing._")
        if self._shown.get("answer") != answer:
            self._shown["answer"] = answer
            await self.query_one("#answer", Markdown).update(for_display(answer))
        for s in sorted(run.steps.values(), key=lambda s: s.index):
            if s.index in self._printed or s.state != "DONE" or s.kind == "user":
                continue
            self._printed.add(s.index)
            self._write_step(steps, s)
        cur = run.current() if state == store.RUNNING else None
        self.query_one("#now", Static).update(
            Text(f"▶ step {cur.index}: {summary(cur, 200)}" if cur else ("▶ starting…" if state == store.RUNNING else "")))
        self.query_one("#info", Static).update(Text(self._info(job)))

    @staticmethod
    def _write_step(log: RichLog, s) -> None:
        secs = f"  {s.seconds:.1f}s" if s.seconds else ""
        if s.kind == "tool":
            log.write(Text.assemble(("● ", "cyan"), (s.tool or "tool", "bold"), " ",
                                    (summary(s, 400).removeprefix(s.tool or "").strip(), "cyan"), (secs, "bright_black")))
            out = s.output.strip().splitlines()
            if out:
                more = [f"… {len(out) - 12} more lines"] if len(out) > 12 else []
                log.write(Text("\n".join("   " + line for line in out[:12] + more), style="bright_black"))
        elif s.text.strip():
            log.write(Text.assemble(("▌ ", "magenta"), ("agent", "bold magenta"), (secs, "bright_black")))
            log.write(RichMarkdown(for_display(s.text)))

    def _info(self, job: Job) -> str:
        m = job.meta
        run = job.run()
        lines = [f"state        {job.state}" + (f" (exit {job.exit_code})" if job.exit_code not in (None, 0) else ""),
                 f"model        {m.model}", f"mode         {'ask (plan mode)' if m.ask else 'work'}",
                 "access       " + {True: "full (--dangerously-skip-permissions)", False: "agy's permission rules",
                                    None: "not recorded"}[m.full_access],
                 f"directory    {m.dir}", f"project      {m.project}", f"job          {m.id}",
                 f"time         {render.duration(job.seconds)}"]
        if run.tokens:
            lines.append(f"tokens       {render.tokens(job).removeprefix('tokens ')}")
        if job.conversation:
            lines.append(f"conversation {job.conversation}")
        if m.parent:
            lines.append(f"follows      {m.parent}")
        rules = job.rules_read()
        if rules:
            lines.append("rule files   " + "; ".join(f"{os.path.basename(p)} {'read' if ok else 'NOT read'}"
                                                     for p, ok in rules.items()))
        lines += ["", "from a shell:", f"  agyw show {m.id}", f"  agyw run --follow-up {m.id} '...'"]
        if job.conversation:
            lines.append(f"  cd {m.dir} && agy --conversation {job.conversation}")
        err = "\n".join(l for l in job.stderr.splitlines() if "Fetching available models" not in l).strip()
        if err:
            lines += ["", "stderr:", err[-2000:]]
        return "\n".join(lines)

    # actions ---------------------------------------------------------------------------------------------------
    def action_new(self) -> None:
        job = self.current()
        d = self.cwd if not self.all or job is None else job.meta.dir
        self.push_screen(StartScreen(self.models, config.load().model, d), self._start)

    def action_follow(self) -> None:
        job = self.current()
        if job is None:
            return
        if job.state == store.RUNNING:
            self.notify("Still running: follow up once it ends.", severity="warning")
            return
        if not job.conversation:
            self.notify("This job has no conversation to continue.", severity="warning")
            return
        self.push_screen(StartScreen(self.models, job.meta.model, job.meta.dir, follow=job),
                         lambda r: self._start(r, follow=job))

    def _start(self, r: dict | None, follow: Job | None = None) -> None:
        if not r:
            return
        try:
            agy.check_model(r["model"])
            job = self.store.start(r["request"], model=r["model"], d=r["dir"], ask=r["ask"], follow=follow)
        except Exception as e:  # noqa: BLE001
            self.notify(str(e), severity="error", timeout=10)
            return
        self.selected = job.id
        if not self.all and job.meta.project != self.project:
            self.all = True
            self._scope()
        self.notify(f"Started {job.meta.title}")
        self.call_later(self.tick)

    def action_cancel(self) -> None:
        job = self.current()
        if job is None or job.state != store.RUNNING:
            return

        def done(yes: bool | None) -> None:
            if yes:
                self.store.cancel(job)
                self.notify(f"Cancelled {job.meta.title}")

        self.push_screen(ConfirmScreen(f"Cancel “{job.meta.title}”? The model stops mid-task."), done)

    def action_open(self) -> None:
        job = self.current()
        if job is None or not job.conversation:
            return
        if job.state == store.RUNNING:
            self.notify("Still running: open it in agy once it ends (two agy processes on one conversation "
                        "can clash).", severity="warning")
            return
        with self.suspend():
            subprocess.run(agy.resume_argv(job.conversation), cwd=job.meta.dir)

    def action_copy(self) -> None:
        job = self.current()
        if job and job.run().answer:
            self.copy_to_clipboard(job.run().answer)
            self.notify("Answer copied (needs a terminal that allows OSC 52 clipboard writes).")

    def action_tab(self, tab_id: str) -> None:
        self.query_one(TabbedContent).active = tab_id

    def action_toggle_all(self) -> None:
        self.all = not self.all
        self._ids = None
        self._scope()
        self.call_later(self.tick)
