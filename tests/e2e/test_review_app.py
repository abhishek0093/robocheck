"""Browser flows from the eng review test plan (2026-10-09), against the real server and web app."""
import json
import re

import pytest
from playwright.sync_api import Page, expect

from robocheck.accounts import SESSION_SECONDS

from .conftest import EMPTY, VIDEO

pytestmark = pytest.mark.e2e


def sign_in(page: Page, server, user="ann"):
    page.goto(server.url)
    page.get_by_label("Username").fill(user)
    page.get_by_label("Password").fill(f"pw-{user}")
    page.get_by_role("button", name="Sign in").click()


def open_video(page: Page, server, user="ann"):
    sign_in(page, server, user)
    page.locator(".video-item", has_text="Not started").first.click()
    expect(page.locator(".ehead")).to_have_text("Subtask 1.1.1")


def status(page: Page) -> str:
    return page.locator(".statusline .word").inner_text()


def select_row(page: Page, name: str):
    page.locator(f".row[aria-label^='{name},']").click()


def wait_paused(page: Page, timeout_s=15) -> float:
    page.wait_for_function("() => { const v = document.querySelector('video'); return v && v.paused && v.currentTime > 0.5 }",
                           timeout=timeout_s * 1000)
    return page.evaluate("document.querySelector('video').currentTime")


def test_sign_in_review_an_episode_and_save(page: Page, server):
    open_video(page, server)
    expect(page.locator(".counts")).to_contain_text("Subtasks 0/5")
    for key in "ajajaj":  # approve 1.1.1-1.1.3, then J lands on the episode close-out row
        page.keyboard.press(key)
        page.wait_for_timeout(150)
    expect(page.locator(".ehead")).to_have_text("Episode 1.1")
    expect(page.locator(".closeout-note")).to_contain_text("3/3 subtasks decided")
    page.keyboard.press("a")
    expect(page.locator(".counts")).to_contain_text("Episodes 1/2")
    page.keyboard.press("Control+s")
    expect(page.locator(".save-status")).to_have_text("Saved")
    saved = json.loads(server.reviews.read_text())
    assert saved["revision"] == 1 and saved["saved_by"] == "ann"
    statuses = {(s["level"], s["start_frame"]): s["review"]["status"] for s in saved["segments"]}
    assert statuses[("episode", 0)] == "approved" and statuses[("subtask", 180)] == "approved"
    assert statuses[("subtask", 300)] == "pending"


def test_selecting_a_segment_plays_exactly_the_segment(page: Page, server):
    """Regression (founder, 2026-10-11): a 1 s lead-in and 0.5 s run-on, dimmed in the zoom strip, made a new step
    look like it began inside the previous one. Playback now starts on the first frame and pauses on the last."""
    open_video(page, server)
    wait_paused(page)
    page.evaluate("""() => { const v = document.querySelector('video'); window.__starts = [];
      v.addEventListener('playing', () => window.__starts.push(v.currentTime)); }""")
    select_row(page, "Subtask 1.1.2")  # frames 90-180
    page.wait_for_function("() => window.__starts.length > 0")
    paused_at = wait_paused(page)
    assert abs(page.evaluate("window.__starts[0]") - 90.5 / 30) <= 1 / 30  # its first frame, not 1 s before
    expect(page.locator(".fbar .fr b")).to_have_text("179")  # its last frame, not 0.5 s after
    assert abs(paused_at - 179.5 / 30) <= 1 / 30
    expect(page.locator(".zoom .pad")).to_have_count(0)  # no dimmed padding


def test_second_save_on_a_stale_revision_asks_before_overwriting(browser, server):
    pages = []
    for user in ("ann", "bo"):
        page = browser.new_context().new_page()
        open_video(page, server, user)
        pages.append(page)
    ann, bo = pages
    ann.keyboard.press("a")
    ann.keyboard.press("Control+s")
    expect(ann.locator(".save-status")).to_have_text("Saved")
    bo.keyboard.press("r")
    expect(bo.locator(".statusline .word")).to_have_text("Rejected")
    bo.keyboard.press("Control+s")
    dialog = bo.get_by_role("dialog")
    expect(dialog).to_contain_text("Changed elsewhere since you opened it")
    expect(dialog).to_contain_text("saved by ann")
    dialog.get_by_role("button", name="Overwrite").click()
    expect(bo.locator(".save-status")).to_have_text("Saved")
    saved = json.loads(server.reviews.read_text())
    assert saved["revision"] == 2 and saved["saved_by"] == "bo"


@pytest.mark.parametrize("status_code, body, message", [
    (200, [], "No episodes yet. Import a LeRobot dataset with make import, then Reload."),
    (500, {"detail": "disk unreadable"}, "Couldn't load the episode list: disk unreadable. Reload the page."),
])
def test_picker_tells_an_empty_folder_and_a_failed_list_apart_from_filters(page: Page, server, status_code, body, message):
    page.route("**/api/videos", lambda route: route.fulfill(status=status_code, content_type="application/json",
                                                            body=json.dumps(body)))
    sign_in(page, server)
    picker = page.get_by_role("dialog", name="Pick an episode")
    expect(picker).to_contain_text(message)
    expect(picker).not_to_contain_text("No episodes match these filters")


def test_switching_video_with_unsaved_changes_asks_and_cancel_keeps_them(page: Page, server):
    open_video(page, server)
    page.keyboard.press("a")
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")
    page.locator(".picker").click()
    page.locator(".video-item", has_text="Problem").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("Save your changes first?")
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_have_count(0)
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")
    page.keyboard.press("?")  # keys work again once the prompt is gone
    expect(page.get_by_role("dialog")).to_contain_text("Keys")


def test_letter_keys_type_instead_of_acting_in_text_fields(page: Page, server):
    open_video(page, server)
    page.locator("#comment").click()
    page.keyboard.type("a note")
    expect(page.locator(".statusline .word")).to_have_text("Pending")
    page.keyboard.press("Enter")
    expect(page.locator(".comment p")).to_have_text("a note")
    assert status(page) == "Pending"


def test_boundary_edit_past_the_episode_is_blocked_with_the_fix(page: Page, server):
    open_video(page, server)
    select_row(page, "Subtask 1.1.3")  # frames 180-300 end with the episode; playback stops on frame 299
    wait_paused(page)
    page.keyboard.press("Shift+ArrowRight")  # frame 309, past the episode's end
    page.keyboard.press("]")
    expect(page.locator(".editor .msg.err")).to_have_text("Extend Episode 1.1 first")
    expect(page.locator(".field").nth(1)).to_contain_text("300")


def test_expired_session_returns_to_sign_in(page: Page, server):
    open_video(page, server)
    server.clock.t += SESSION_SECONDS + 1
    page.keyboard.press("a")
    expect(page.get_by_label("Password")).to_be_visible()


def test_damaged_reviews_file_shows_the_error_and_disables_save(page: Page, server):
    server.reviews.parent.mkdir()
    server.reviews.write_text("<<<<<<< HEAD\n{")
    sign_in(page, server)
    page.locator(".video-item", has_text="can't be read").click()
    expect(page.locator(".stage-msg")).to_contain_text("reviews/vid_00000.json can't be read")
    expect(page.get_by_role("button", name="Save ⌘S")).to_be_disabled()
    assert server.reviews.read_text() == "<<<<<<< HEAD\n{"


def test_undo_and_redo_in_the_page(page: Page, server):
    open_video(page, server)
    page.keyboard.press("a")
    expect(page.locator(".statusline .word")).to_have_text("Approved")
    page.keyboard.press("Control+z")
    expect(page.locator(".statusline .word")).to_have_text("Pending")
    expect(page.locator(".toast")).to_contain_text("Undid: Approved Subtask 1.1.1")
    page.keyboard.press("Control+Shift+z")
    expect(page.locator(".statusline .word")).to_have_text("Approved")


def test_edit_while_the_server_is_down_shows_the_banner_and_retries(page: Page, server):
    open_video(page, server)
    server.live.stop()
    page.keyboard.press("a")
    banner = page.locator(".banner")
    expect(banner).to_contain_text("server not responding")
    expect(page.get_by_role("button", name="Approve A")).to_be_disabled()
    page.keyboard.press("r")  # edit keys are paused, nothing is queued behind the failure
    server.live.start()
    banner.get_by_role("button", name="Retry").click()
    expect(banner).to_have_count(0)
    expect(page.locator(".statusline .word")).to_have_text("Approved")


def test_wrong_password_keeps_the_username_and_sign_out_returns_to_sign_in(page: Page, server):
    page.goto(server.url)
    page.get_by_label("Username").fill("ann")
    page.get_by_label("Password").fill("not-the-password")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("alert")).to_have_text("Username or password is wrong")
    expect(page.get_by_label("Username")).to_have_value("ann")
    expect(page.get_by_label("Password")).to_have_value("")
    page.get_by_label("Password").fill("pw-ann")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("button", name="Sign out")).to_be_visible()
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_label("Password")).to_be_visible()
    page.reload()
    expect(page.get_by_label("Password")).to_be_visible()  # the session really ended


def test_a_key_pressed_as_the_video_appears_is_not_lost(page: Page, server):
    """Regression (investigation 2026-10-11): the key listener was re-attached after each render, so a key pressed
    between React showing the video and that effect running went to the old handler, which had no video yet. The
    suite's "open, then press A" tests failed now and then because of it."""
    sign_in(page, server)
    page.evaluate("""() => new MutationObserver((_, obs) => {
        const h = document.querySelector('.ehead');
        if (h && h.textContent === 'Subtask 1.1.1') {
          obs.disconnect();
          window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a' })); // in the same task as the render
        }
      }).observe(document.body, { childList: true, subtree: true, characterData: true })""")
    page.locator(".video-item", has_text="Not started").first.click()
    expect(page.locator(".statusline .word")).to_have_text("Approved")


def hold_saves(page: Page) -> list:
    """Hold every save (PUT) until the test calls .continue_() on it; other requests pass straight through."""
    held = []
    page.route("**/api/videos/*", lambda route: held.append(route) if route.request.method == "PUT" else route.continue_())
    return held


def wait_until(page: Page, ready, timeout_ms=5000):
    for _ in range(timeout_ms // 50):
        if ready():
            return
        page.wait_for_timeout(50)
    raise AssertionError("timed out")


def saved_subtask(server, start: int) -> dict:
    saved = json.loads(server.reviews.read_text())
    return next(s for s in saved["segments"] if s["level"] == "subtask" and s["start_frame"] == start)


def test_a_change_made_while_a_save_is_on_its_way_is_kept(page: Page, server):
    """Regression (pre-publish review C2): the save's answer replaced the newer change in the undo history, so an
    approval made during a slow save went back to pending and the page claimed 0 unsaved changes."""
    open_video(page, server)
    page.keyboard.press("a")  # approve 1.1.1
    expect(page.get_by_text("1 unsaved change")).to_be_visible()
    held = hold_saves(page)
    page.keyboard.press("Control+s")
    wait_until(page, lambda: held)
    page.keyboard.press("j")
    page.keyboard.press("a")  # approve 1.1.2 while the save is held
    expect(page.locator(".ehead")).to_have_text("Subtask 1.1.2")
    expect(page.locator(".statusline .word")).to_have_text("Approved")
    held[0].continue_()
    expect(page.locator(".save-status")).to_have_text("Saved")
    expect(page.locator(".statusline .word")).to_have_text("Approved")  # 1.1.2 is still approved
    expect(page.get_by_text("1 unsaved change")).to_be_visible()
    assert saved_subtask(server, 0)["review"]["status"] == "approved"
    assert saved_subtask(server, 90)["review"]["status"] == "pending"  # not in the save it was made during
    page.keyboard.press("Control+z")
    expect(page.locator(".statusline .word")).to_have_text("Pending")
    expect(page.get_by_text(re.compile("unsaved change"))).to_have_count(0)  # back to the saved state


def test_saving_again_while_a_save_is_on_its_way_sends_nothing_more(page: Page, server):
    """Regression (pre-publish review C1): a held or repeated ⌘S sent a second save from the same revision, which
    the server answers with a conflict against the reviewer's own first save."""
    open_video(page, server)
    page.keyboard.press("a")
    expect(page.get_by_text("1 unsaved change")).to_be_visible()
    held = hold_saves(page)
    page.keyboard.press("Control+s")
    wait_until(page, lambda: held)
    page.keyboard.press("Control+s")
    page.wait_for_timeout(300)  # time for a second request to be sent, if it is
    assert len(held) == 1
    held[0].continue_()
    expect(page.locator(".save-status")).to_have_text("Saved")
    expect(page.get_by_role("dialog")).to_have_count(0)  # no conflict dialog


def test_cmd_s_while_typing_a_description_saves_the_typed_text(page: Page, server):
    """Regression (pre-publish review C3): ⌘S in the description saved the text from before the typing, said
    Saved with 0 unsaved changes, and the tab could then close without a warning."""
    open_video(page, server)
    page.locator("#desc").click()
    page.keyboard.press("End")
    page.keyboard.type(" quickly")
    page.keyboard.press("Control+s")
    expect(page.locator(".save-status")).to_have_text("Saved")
    assert saved_subtask(server, 0)["text"] == "Pick up a polybag quickly"
    expect(page.get_by_text(re.compile("unsaved change"))).to_have_count(0)
    expect(page.locator("#desc")).to_be_focused()


def test_the_picker_marks_model_drafts_until_every_step_is_decided_then_ticks_them(page: Page, server):
    sign_in(page, server)
    drafted, plain = page.locator(".video-item", has_text=VIDEO), page.locator(".video-item", has_text=EMPTY)
    expect(drafted.locator(".gl.model")).to_have_count(1)
    expect(drafted.get_by_role("img", name="Model draft to review")).to_be_visible()
    expect(plain.locator(".gl")).to_have_count(0)  # no draft and nothing decided: no sign
    body = page.request.get(f"{server.url}/api/videos/{VIDEO}").json()
    for s in body["doc"]["segments"]:
        s["review"]["status"] = "approved"
    assert page.request.put(f"{server.url}/api/videos/{VIDEO}", data={"doc": body["doc"], "base_revision": 0}).ok
    page.reload()
    expect(drafted.locator(".vstatus")).to_have_text("Reviewed")
    expect(drafted.locator(".gl.approved")).to_have_count(1)
    expect(drafted.locator(".gl.model")).to_have_count(0)
