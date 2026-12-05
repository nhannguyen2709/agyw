import asyncio

from textual.widgets import DataTable, TextArea

from agyw.store import Store
from agyw.tui import AgywApp, ConfirmScreen, StartScreen


async def _until(app, cond, tries=150):
    for _ in range(tries):
        await app.tick()
        if cond():
            return True
        await asyncio.sleep(0.1)
    return False


def test_tui_lists_shows_starts_follows_and_cancels(env):
    s = Store()
    first = s.start("first question", model="gemini-4-neon-high", d=str(env["alpha"]))
    other = s.start("other project", model="gemini-4-neon-high", d=str(env["beta"]))
    for j in (first, other):
        s.wait(j, timeout=30)

    async def scenario():
        app = AgywApp(cwd=str(env["alpha"]))
        async with app.run_test(size=(170, 50)) as pilot:
            await pilot.pause()
            table = app.query_one(DataTable)
            assert table.row_count == 1                      # this project only
            assert "echo: first question" in app._shown["answer"]
            await pilot.press("a")
            assert await _until(app, lambda: table.row_count == 2)
            await pilot.press("a")
            assert await _until(app, lambda: table.row_count == 1)

            await pilot.press("n")
            await pilot.pause()
            assert isinstance(app.screen, StartScreen)
            app.screen.query_one(TextArea).text = "second question"
            await pilot.press("ctrl+s")
            assert await _until(app, lambda: app.current() and app.current().meta.title == "second question"
                                and app.current().finished)
            assert "echo: second question" in app._shown["answer"]
            assert table.row_count == 2

            await pilot.press("f")
            await pilot.pause()
            assert isinstance(app.screen, StartScreen) and app.screen.follow is not None
            app.screen.query_one(TextArea).text = "and a follow-up"
            await pilot.press("ctrl+s")
            assert await _until(app, lambda: app.current().meta.title == "and a follow-up" and app.current().finished)
            assert app.current().conversation == s.list(str(env["alpha"]))[1].conversation

            await pilot.press("n")
            await pilot.pause()
            app.screen.query_one(TextArea).text = "SLEEP 60"
            await pilot.press("ctrl+s")
            assert await _until(app, lambda: app.current().meta.title == "SLEEP 60" and app.current().run().steps)
            await pilot.press("x")
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("y")
            assert await _until(app, lambda: app.current().state == "cancelled")

    asyncio.run(scenario())
