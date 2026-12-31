"""Labelling with Claude from the Overview: paste a key, write the guide, send. Claude is a stand-in; nothing leaves."""
import threading

import pytest
from playwright.sync_api import Page, expect

from robocheck import label, learn, llm, tasks

from .test_overview import loop, open_overview  # noqa: F401

pytestmark = pytest.mark.e2e
GUIDE = "# Guide\n\n## What the videos show\nA robot.\n\n## Steps\n\n### pick food\nAt the start.\n"


@pytest.fixture
def claude(loop, tmp_path_factory, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    asked, sent, go, broke = [], threading.Event(), threading.Event(), []

    def check(key):
        if key != "good-key":
            raise llm.CantAsk("https://api.anthropic.com refused the API key; check it, or make a new one")
        llm.save_key(llm.ANTHROPIC, key)

    def ask(model, system, parts, schema):
        asked.append(parts)
        sent.set()
        assert go.wait(20)
        if broke:
            raise llm.CantAsk(broke[0])
        return llm.Answer({"steps": [{"name": "pick food", "start": 0}]}, model.name, 1000, 100)

    def spawn(root, key, module, log, extra, **about):  # as learn.spawn, but a thread
        lock = learn.take_lock(root)
        learn.write_state(root, status="running", key=key, stage="Starting", detail="", pid=None, log="log", **about)
        task = tasks.load(root, key)

        def body():
            with lock:
                label.run(root, task, label.choose(root, task, [int(e) for e in extra], False), label.read_guide(root, key), llm.Model())
        threading.Thread(target=body, daemon=True).start()
    monkeypatch.setattr(llm, "save_claude_key", check)
    monkeypatch.setattr(llm, "ask", ask)
    monkeypatch.setattr(learn, "spawn", spawn)
    yield asked, sent, go, broke
    go.set()


def test_paste_a_key_write_the_guide_and_draft(page: Page, loop, claude):  # noqa: F811
    asked, sent, go, _ = claude
    open_overview(page, loop)
    field = page.get_by_label("Anthropic API key")
    expect(field).to_have_attribute("type", "password")
    expect(page.get_by_label("Labelling guide")).to_be_visible()  # it can be written before there is a key
    field.fill("bad-key")
    page.get_by_role("button", name="Save key").click()
    expect(page.get_by_role("alert")).to_contain_text("refused the API key")
    field.fill("good-key")
    field.press("Enter")
    expect(page.get_by_text("API key saved.")).to_be_visible()
    expect(page.get_by_role("alert")).to_have_count(0)
    assert "good-key" not in page.content()

    start = page.get_by_role("button", name="Try it on 4 episodes")
    expect(start).to_be_disabled()  # the guide is still empty
    why = page.locator("#claude-why")
    expect(why).to_contain_text("Not ready yet. The guide: write what the videos show")
    guide = page.get_by_label("Labelling guide")
    guide.fill("## What the videos show\nAn arm.\n\n## Steps\nPick the best ones yourself.\n")
    expect(why).to_contain_text('list the steps under "## Steps", each as a line like "### pick up mug"')  # while still in the box
    expect(start).to_be_disabled()
    guide.fill(GUIDE)
    page.get_by_role("heading", level=1).click()
    expect(start).to_be_enabled()
    expect(why).to_have_count(0)
    expect(page.locator("#claude-sends")).to_contain_text("Sends still frames of 4 episodes (ep 0, 1, 2, 4;")
    guide.fill(GUIDE + "\nMore.\n")
    assert asked == []
    start.click()  # straight from the box: one press is enough, and the run follows what was typed last
    expect(page.locator("#ov-why")).to_contain_text("Drafting labels with Claude · 1 of 4")
    assert sent.wait(10) and "More." in asked[0][0]
    now = page.get_by_role("region", name="Draft labels with Claude")
    expect(now.get_by_role("status")).to_contain_text("Claude is drafting: 0 of 4 done")
    expect(now.get_by_role("row", name="ep 0")).to_contain_text("Claude is working on it")
    expect(now.get_by_role("row", name="ep 4")).to_contain_text("Waiting")
    expect(now.get_by_role("button", name="Stop")).to_be_enabled()
    go.set()
    expect(now.get_by_role("row", name="ep 4")).to_contain_text("1 step drafted", timeout=10_000)
    expect(page.get_by_text("Last run: 4 drafted, about $0.02.")).to_be_visible(timeout=10_000)
    expect(page.get_by_role("button", name="Draft the other 6 episodes")).to_be_enabled()
    page.keyboard.press("Escape")
    page.keyboard.press("Shift+J")
    expect(page.locator(".draft-source")).to_contain_text("Draft: AI draft 1")


def test_a_guide_left_open_is_kept_and_a_key_can_be_removed(page: Page, loop, claude):  # noqa: F811
    llm.save_key(llm.ANTHROPIC, "good-key")
    open_overview(page, loop)
    page.get_by_label("Labelling guide").fill("Half a guide")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Overview").click()
    expect(page.get_by_label("Labelling guide")).to_have_value("Half a guide")
    page.get_by_role("button", name="Remove").click()
    expect(page.get_by_label("Anthropic API key")).to_be_visible()
    assert llm.saved_keys() == {} and label.guide_path(loop.root, loop.key).read_text() == "Half a guide"


def test_a_run_that_can_not_go_on_says_why_beside_the_button(page: Page, loop, claude):  # noqa: F811
    _, _, go, broke = claude
    llm.save_key(llm.ANTHROPIC, "good-key")
    tasks.write_atomic(label.guide_path(loop.root, loop.key), GUIDE)
    broke.append("Your Anthropic account has no API credit. Buy some at https://platform.claude.com/settings/billing, then try again")
    go.set()
    open_overview(page, loop)
    page.get_by_role("button", name="Try it on 4 episodes").click()
    alert = page.get_by_role("region", name="Draft labels with Claude").get_by_role("alert")
    expect(alert).to_contain_text("Stopped before any draft was made. Your Anthropic account has no API credit.", timeout=10_000)
    expect(alert.get_by_role("link")).to_have_attribute("href", "https://platform.claude.com/settings/billing")
    expect(page.get_by_role("button", name="Try it on 4 episodes")).to_be_enabled()  # still the first try
    expect(page.get_by_text("AI draft")).to_have_count(0)
