"""Browser flows from the eng review test plan (2026-10-09), against the real server and web app."""
import json

import pytest
from playwright.sync_api import Page, expect

from egoreview.accounts import SESSION_SECONDS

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


def test_selecting_a_segment_plays_only_its_padded_range(page: Page, server):
    open_video(page, server)
    select_row(page, "Subtask 1.1.2")  # frames 90-180: plays 2.0 s to 6.5 s, then pauses
    assert abs(wait_paused(page) - 6.5) <= 1 / 30 + 0.02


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
    select_row(page, "Subtask 1.1.3")  # frames 180-300 end with the episode; playback stops at frame 315
    wait_paused(page)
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
