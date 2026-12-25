"""The Overview and the model update in the browser, on synthetic features (tests/loop_data.py)."""
import json
import shutil
import threading
from types import SimpleNamespace

import pytest
from loop_data import STEPS, folder, model_files_for, review, vid
from playwright.sync_api import Page, expect

from robocheck import features, learn

from .test_review_app import sign_in

pytestmark = pytest.mark.e2e


@pytest.fixture
def loop(server, clip, monkeypatch):
    shutil.rmtree(server.root / "episodes")  # only the task's episodes
    task = folder(server.root, 10)
    shutil.copy(clip, server.root / "v.mp4")
    monkeypatch.setattr(learn, "missing_packages", lambda: [])
    monkeypatch.setattr(features, "weights_path", lambda: server.root / "v.mp4")  # there
    return SimpleNamespace(url=server.url, root=server.root, key=task.key)


def open_overview(page: Page, loop, episode="ep 0"):
    sign_in(page, loop)
    page.locator(".video-item", has=page.get_by_text(episode, exact=True)).click()
    expect(page.locator(".draft-source")).to_be_visible()
    page.get_by_role("button", name="Overview").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("set · Restock")


def button(page):
    return page.get_by_role("button", name="Update model")


def test_nothing_reviewed_yet_says_what_to_do_first(page: Page, loop):
    open_overview(page, loop)
    expect(page.get_by_role("heading", level=1)).to_be_focused()
    expect(button(page)).to_be_disabled()
    expect(page.locator("#ov-why")).to_have_text("Review 4 more episodes to train the first model.")
    page.get_by_role("button", name="Review next episode").click()
    expect(page.locator(".picker")).to_contain_text("ep 1")


def test_the_overview_keeps_unsaved_edits_and_undo_and_takes_no_review_keys(page: Page, loop):
    sign_in(page, loop)
    page.locator(".video-item").first.click()
    expect(page.locator(".draft-source")).to_be_visible()
    page.keyboard.press("a")
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")
    page.get_by_role("button", name="Overview").click()
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    for key in "ara ":
        page.keyboard.press(key)
    assert page.evaluate("document.querySelector('video').paused")
    page.keyboard.press("Escape")
    expect(page.locator(".overview")).to_have_count(0)
    expect(page.locator("#overview-link")).to_be_focused()
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")
    page.keyboard.press("Control+z")
    expect(page.locator(".unsaved")).to_have_count(0)


def test_update_model_trains_scores_and_drafts(page: Page, loop, monkeypatch):
    pytest.importorskip("torch")
    monkeypatch.setattr(learn.run, "__defaults__", (False, 60))

    def start(root, key, drafts_only=False):  # as learn.start, but a thread with a short training
        lock = learn.take_lock(root)
        learn.write_state(root, status="running", key=key, stage="Starting", detail="", pid=None, log="log")

        def body():
            with lock:
                learn.main(root, key, drafts_only)
        threading.Thread(target=body, daemon=True).start()
    monkeypatch.setattr(learn, "start", start)
    for i in range(4):
        review(loop.root, i)
    open_overview(page, loop, "ep 4")
    expect(button(page)).to_be_enabled()
    button(page).click()
    expect(page.locator("#ov-why")).to_have_text("No new reviews since Model 1.", timeout=60_000)
    row = page.get_by_role("row", name="Model 1")
    expect(row).to_contain_text("3 episodes")
    expect(row).to_contain_text("In use")
    expect(page.get_by_text("4 test episodes are needed to judge Model 1, 1 so far.")).to_be_visible()
    expect(page.get_by_role("row", name="Wrong name")).to_contain_text("4")
    page.keyboard.press("Escape")
    expect(page.locator(".draft-source")).to_contain_text("Draft: Dataset labels")  # the open episode did not change
    page.keyboard.press("Shift+J")
    expect(page.locator(".draft-source")).to_contain_text("Draft: Model 1")


def test_a_run_shows_in_the_header_after_a_reload_and_reads_stopped_when_it_dies(page: Page, loop):
    lock = learn.take_lock(loop.root)
    learn.write_state(loop.root, status="running", key=loop.key, stage="Reading video", detail="5 of 16", pid=None, log="log")
    for i in range(4):
        review(loop.root, i)
    open_overview(page, loop, "ep 4")
    expect(page.locator("#ov-why")).to_have_text("Updating model · reading video 5 of 16")
    expect(page.get_by_role("button", name="Stop")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".runline")).to_have_text("Updating model · reading video 5 of 16")
    lock.close()
    expect(page.locator(".runline")).to_have_text("Model update stopped", timeout=10_000)
    page.locator(".runline").click()
    expect(page.locator("#ov-why")).to_contain_text("Stopped. Videos already read are kept.")
    expect(button(page)).to_be_enabled()
    page.keyboard.press("Escape")
    expect(page.locator(".runline")).to_have_count(0)


def test_missing_packages_and_a_failure_say_what_to_do(page: Page, loop, monkeypatch):
    for i in range(4):
        review(loop.root, i)
    missing = ["torch"]
    monkeypatch.setattr(learn, "missing_packages", lambda: missing)
    learn.write_state(loop.root, status="failed", key=loop.key, stage="Training", detail="", pid=1, log="models/k/log.txt",
                      error="out of memory")
    open_overview(page, loop, "ep 4")
    expect(page.locator("#ov-why")).to_contain_text("Training failed: out of memory. The log is models/k/log.txt.")
    expect(page.locator("#ov-why")).to_contain_text("make install-ml")
    expect(button(page)).to_be_disabled()
    missing.clear()  # installed meanwhile: no restart
    page.get_by_role("button", name="Check again").click()
    expect(button(page)).to_be_enabled()


@pytest.mark.parametrize("new_steps, old_steps, current, text", [
    (STEPS, STEPS[:1], 2, "Model 2 matches your labels better than Model 1 on 4 of 4 test episodes."),
    (STEPS[:1], STEPS, 1, "Model 2 did worse than Model 1 on 4 of 4 test episodes. Model 1 stays in use."),
    (STEPS, STEPS, 2, "Too close to call: Model 2 and Model 1 score about the same on the 4 test episodes."),
])
def test_the_verdict_and_choosing_a_model(page: Page, loop, monkeypatch, new_steps, old_steps, current, text):
    folder(loop.root, 16)
    for i in range(16):
        if i != 4:
            review(loop.root, i)
    model_files_for(loop.root, loop.key, 1, old_steps, (3, 7, 11, 15))
    model_files_for(loop.root, loop.key, 2, new_steps, (3, 7, 11, 15), compared_with=1)
    (loop.root / "models" / loop.key / "current").write_text(f"{current}\n")
    (loop.root / "reviews" / f"{vid(0)}.json").write_text("{")
    started = []
    monkeypatch.setattr(learn, "start", lambda root, key, drafts_only=False: started.append((key, drafts_only)))
    open_overview(page, loop, "ep 4")
    expect(page.get_by_text(text)).to_be_visible()
    expect(page.locator(".msg.err")).to_contain_text("ep 0: reviews/")
    page.get_by_role("button", name="Use this model").click()
    expect(page.get_by_role("row", name=f"Model {3 - current}")).to_contain_text("In use")
    assert started == [(loop.key, True)]
    assert (loop.root / "models" / loop.key / "current").read_text().strip() == str(3 - current)
