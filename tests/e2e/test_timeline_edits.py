# The gap menu (plan 2026-10-11 #3) and playback that follows a boundary edit at once (plan 2026-10-11 #2). The
# synthetic clip's Episode 1.1 holds Subtask 1.1.1 (0-90), 1.1.2 (90-180) and 1.1.3 (180-300); vid_00002's Episode 1.1
# [0, 120) holds 0-50 and 80-120, with no episode in 120-180.
import re

import pytest
from playwright.sync_api import Page, expect

from .test_decisions import open_clip
from .test_review_app import open_video, select_row, wait_paused
from .test_structure import frames, head, menu, toast

pytestmark = pytest.mark.e2e


@pytest.fixture(autouse=True)
def smallest_supported_window(page: Page):
    page.set_viewport_size({"width": 1280, "height": 800})  # the app's minimum (DESIGN.md Layout)

STARTS = """() => { const v = document.querySelector('video'); window.__starts = [];
  v.addEventListener('playing', () => window.__starts.push(Math.floor(v.currentTime * 30 + 1e-6))); }"""


def shown(page: Page) -> int:
    return int(page.locator(".fbar .fr b").inner_text().replace(",", ""))


def zoom_point(page: Page, frame: int) -> tuple[float, float]:
    """Screen point of a frame in the zoom strip, measured on the selected block."""
    box = page.locator(".zoom .zblk.sel").bounding_box()
    start, end = frames(page)
    return box["x"] + (frame - start) * box["width"] / (end - start), box["y"] + box["height"] / 2


def first_play(page: Page) -> int:
    page.wait_for_function("() => window.__starts.length > 0")
    return page.evaluate("window.__starts[0]")


def test_right_click_or_double_click_in_a_gap_fills_it_from_the_last_block_to_the_next(page: Page, server):
    open_clip(page, server, "00002")
    expect(head(page)).to_have_text("Subtask 1.1.1")  # 0-50, then a gap to 80
    wait_paused(page)
    x, y = zoom_point(page, 65)
    page.mouse.click(x, y, button="right")
    expect(menu(page).get_by_role("menuitem")).to_have_text(["Add subtask · f50–f80 (1.00 s)", "Mark it idle"])
    page.keyboard.press("Escape")
    expect(menu(page)).to_have_count(0)
    page.mouse.dblclick(x, y)
    menu(page).get_by_role("menuitem", name=re.compile("^Add subtask")).click()
    expect(toast(page)).to_have_text("Added Subtask 1.1.2 · 'Seal the bag' is now 1.1.3 · ⌘Z to undo")
    expect(head(page)).to_have_text("Subtask 1.1.2")
    assert frames(page) == (50, 80)
    expect(page.locator("#desc")).to_be_focused()


def lane_point(page: Page, lane: str, frame: int, frames_in_video: int = 600) -> tuple[float, float]:
    track = page.locator(".lane", has_text=lane).locator(".track").bounding_box()
    return track["x"] + track["width"] * (frame + 0.5) / frames_in_video, track["y"] + track["height"] / 2


def test_a_stretch_of_a_cycle_with_no_episode_offers_the_episode_then_its_subtask(page: Page, server):
    """Plan 2026-10-11 (gap parents): the founder's Cycle 1 had no episode after Episode 1.4; a double-click there
    only said "No episode here". Now the menu offers the missing episode, and then a subtask inside it."""
    open_clip(page, server, "00002")  # Cycle 1 [0, 300): Episode 1.1 [0, 120), nothing in [120, 180), Episode 1.2 [180, 300)
    wait_paused(page)
    page.mouse.dblclick(*lane_point(page, "Subtask", 150))
    expect(menu(page).get_by_role("menuitem")).to_have_text(["Add episode · f120–f180 (2.00 s)"])
    menu(page).get_by_role("menuitem").click()
    expect(toast(page)).to_have_text("Added Episode 1.2 · 'Pack one shirt' is now 1.3 · ⌘Z to undo")
    expect(head(page)).to_have_text("Episode 1.2")
    expect(page.locator("#desc")).to_be_focused()  # an episode's text is the task name
    page.keyboard.type("Fold and stack the packed shirt")
    page.keyboard.press("Enter")
    page.mouse.click(*lane_point(page, "Subtask", 150), button="right")
    expect(menu(page).get_by_role("menuitem")).to_have_text(["Add subtask · f120–f180 (2.00 s)", "Mark it idle"])


def test_outside_every_cycle_the_menu_offers_a_cycle_and_a_block_right_click_opens_its_row_menu(page: Page, server):
    open_clip(page, server, "00002")  # no cycle in [300, 600)
    wait_paused(page)
    page.mouse.click(*lane_point(page, "Cycle + other", 450), button="right")
    expect(menu(page).get_by_role("menuitem")).to_have_text(
        ["Add cycle · f300–f600 (10.00 s)", "Add other segment · f300–f600 (10.00 s)", "Mark it idle"])
    page.keyboard.press("Escape")
    page.mouse.click(*lane_point(page, "Subtask", 450), button="right")
    expect(menu(page).get_by_role("menuitem")).to_have_text(["Add cycle · f300–f600 (10.00 s)"])
    page.keyboard.press("Escape")
    x, y = zoom_point(page, 25)
    page.mouse.click(x, y, button="right")  # on Subtask 1.1.1's block
    expect(menu(page)).to_have_attribute("aria-label", "Actions for Subtask 1.1.1")


def test_a_drag_never_replays_and_space_plays_from_the_new_start(page: Page, server):
    """Regression (founder, 2026-10-11): releasing a drag also clicked the block, which replayed the segment from
    the bounds the server had not answered yet, so a start dragged earlier still played from the old start."""
    open_video(page, server)
    select_row(page, "Subtask 1.1.2")  # 90-180
    wait_paused(page)
    page.evaluate(STARTS)
    handle = page.locator(".zoom .zblk.sel .handle.start").bounding_box()
    x, y = handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2
    px = page.locator(".zoom .zblk.sel").bounding_box()["width"] / 90  # pixels per frame
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 15 * px, y, steps=3)
    page.mouse.move(x - 30 * px, y, steps=3)
    page.mouse.up()
    expect(toast(page)).to_contain_text("Moved Subtask 1.1.2")
    start, _ = frames(page)
    assert 55 <= start <= 65
    page.wait_for_timeout(300)
    assert page.evaluate("document.querySelector('video').paused") and page.evaluate("window.__starts.length") == 0
    assert shown(page) == start  # the video shows the new first frame
    page.keyboard.press("Space")
    assert first_play(page) == start


def test_selecting_then_pausing_at_once_stays_in_the_new_segment(page: Page, server):
    """Regression: the pause snapped the video back to the frame the previous segment last showed."""
    open_video(page, server)
    wait_paused(page)  # Subtask 1.1.1's last frame, 89
    select_row(page, "Subtask 1.1.3")  # 180-300
    page.keyboard.press("Space")
    page.wait_for_timeout(600)
    assert 180 <= shown(page) < 300 and 180 <= page.evaluate("Math.floor(document.querySelector('video').currentTime * 30)") < 300


def test_space_after_an_end_edit_replays_the_edited_segment(page: Page, server):
    """Regression: after a step and ], Space played on past the end while a row click replayed the segment."""
    open_video(page, server)
    wait_paused(page)  # 89
    page.keyboard.press("Shift+ArrowLeft")
    page.keyboard.press("Shift+ArrowLeft")  # 69
    page.keyboard.press("]")
    expect(toast(page)).to_contain_text("Moved Subtask 1.1.1")
    page.evaluate(STARTS)
    page.keyboard.press("Space")
    assert first_play(page) == 0
    wait_paused(page)
    assert shown(page) == 69  # the edited segment's last frame


def test_an_end_and_a_start_sent_before_the_first_answer_keep_both(page: Page, server):
    """Regression (eng review): a [ pressed before the ] reached the server used the end from before the ], undoing
    it. Both keys go out in one task, so the second one runs before any answer and before React renders."""
    open_video(page, server)
    wait_paused(page)
    page.keyboard.press("Shift+ArrowLeft")
    page.keyboard.press("Shift+ArrowLeft")  # 69
    page.evaluate("""() => { for (const key of [']', '[']) window.dispatchEvent(new KeyboardEvent('keydown', { key })); }""")
    expect(toast(page)).to_contain_text("Moved Subtask 1.1.1")
    page.wait_for_timeout(500)
    assert frames(page) == (69, 70)
