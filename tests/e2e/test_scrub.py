# Move the playhead anywhere, numbered hover names, delete a whole episode, and a zoom strip that follows the
# playhead and scrolls (plan 2026-10-12). The synthetic clip (600 frames) has Cycle 1 [0, 600) with Episode 1.1
# [0, 300) holding Subtask 1.1.1 (0-90), 1.1.2 "Insert the shirt" (90-180) and 1.1.3 (180-300), and Episode 1.2
# [300, 600) holding 1.2.1 (300-450) and 1.2.2 (450-600). With a subtask of Episode 1.1 selected, the zoom strip
# shows frames 0-450.
import re
import sys

import pytest
from playwright.sync_api import Page, expect

from .test_decisions import open_clip, zoom_block
from .test_review_app import open_video, select_row, wait_paused
from .test_structure import MOD, head, row_of, toast
from .test_timeline_edits import STARTS, first_play, lane_point, shown, zoom_point

pytestmark = pytest.mark.e2e


@pytest.fixture(autouse=True)
def smallest_supported_window(page: Page):
    page.set_viewport_size({"width": 1280, "height": 800})  # the app's minimum (DESIGN.md Layout)


def paused(page: Page) -> bool:
    return page.evaluate("document.querySelector('video').paused")


def zph_share(page: Page) -> float:
    """Where the zoom strip's playhead line sits, as a share of the strip's width (outside 0-1: out of view)."""
    return page.evaluate("parseFloat(document.querySelector('.zoom .zph').style.left) / 100")


def center(box) -> tuple[float, float]:
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def test_dragging_the_lanes_cap_moves_the_playhead_by_the_distance_dragged(page: Page, server):
    open_video(page, server)
    wait_paused(page)  # Subtask 1.1.1's last frame, 89
    page.wait_for_timeout(200)
    start = shown(page)
    x, y = center(page.locator(".lanes .phcap").bounding_box())
    width = page.locator(".lanes .track").first.bounding_box()["width"]
    page.mouse.move(x + 3, y)  # a press a little off the line does not jump there
    page.mouse.down()
    page.mouse.up()
    page.wait_for_timeout(200)
    assert shown(page) == start
    page.mouse.move(x + 3, y)
    page.mouse.down()
    page.mouse.move(x + 33, y, steps=4)
    expect(page.locator(".fbar .fr b")).not_to_have_text(str(start))  # the counter follows the pointer
    page.mouse.move(x + 63, y, steps=4)
    page.mouse.up()
    expected = start + round(60 / width * 600)
    page.wait_for_timeout(400)
    assert abs(shown(page) - expected) <= 1
    assert paused(page)  # it was paused, so it stays paused
    expect(head(page)).to_have_text("Subtask 1.1.1")


def test_a_drag_on_the_zoom_ruler_while_playing_plays_the_subtask_where_it_was_let_go(page: Page, server):
    open_video(page, server)
    wait_paused(page)
    page.keyboard.press(" ")  # at the segment's end: replays Subtask 1.1.1 from frame 0
    # Under way, so that replay's own 'playing' event (at frame 0) has fired before the probe goes in.
    page.wait_for_function("() => document.querySelector('video').currentTime > 0.3")
    page.evaluate(STARTS)
    ruler = page.locator(".zruler").bounding_box()
    y = ruler["y"] + 4
    page.mouse.move(ruler["x"] + ruler["width"] * 0.3, y)
    page.mouse.down()
    page.mouse.move(ruler["x"] + ruler["width"] * 0.45, y, steps=4)
    assert paused(page)  # the video shows the frame under the pointer while dragging
    page.mouse.move(ruler["x"] + ruler["width"] * 0.6, y, steps=4)
    page.mouse.up()
    assert abs(first_play(page) - 270) <= 1  # 0.6 of frames 0-450
    page.wait_for_timeout(500)
    assert not paused(page) and shown(page) > 270
    # Outside Subtask 1.1.1, what plays is selected and stops at its end, as a click on it would (QA 2026-12-19).
    expect(head(page)).to_have_text("Subtask 1.1.3")
    wait_paused(page)
    assert shown(page) == 299


def test_a_click_inside_the_selected_block_moves_the_playhead_and_keeps_playing_or_paused(page: Page, server):
    open_video(page, server)
    select_row(page, "Subtask 1.1.2")  # 90-180
    wait_paused(page)
    page.evaluate(STARTS)
    page.mouse.click(*zoom_point(page, 120))
    page.wait_for_timeout(300)
    assert abs(shown(page) - 120) <= 1 and paused(page)  # paused stays paused: no replay from the start
    assert page.evaluate("window.__starts.length") == 0
    expect(head(page)).to_have_text("Subtask 1.1.2")
    page.keyboard.press(" ")  # plays on from the click
    assert abs(first_play(page) - 120) <= 1
    page.mouse.click(*zoom_point(page, 160))  # playing keeps playing from the click, then pauses at the end
    page.wait_for_timeout(150)
    assert not paused(page) and 160 <= shown(page) <= 179
    wait_paused(page)
    assert shown(page) == 179
    expect(head(page)).to_have_text("Subtask 1.1.2")
    # In the lanes too: a click inside the selected episode moves the playhead and keeps the selection.
    page.locator(".row:not(.closeout)[aria-label^='Episode 1.1,']").click()
    wait_paused(page)
    page.mouse.click(*lane_point(page, "Episode", 200))
    page.wait_for_timeout(300)
    assert abs(shown(page) - 200) <= 1 and paused(page)
    expect(head(page)).to_have_text("Episode 1.1")
    # A click on another block still selects it and plays it from its start.
    page.mouse.click(*lane_point(page, "Episode", 450))
    expect(head(page)).to_have_text("Episode 1.2")


def test_right_click_and_ctrl_click_open_menus_without_moving_the_playhead(page: Page, server):
    open_video(page, server)
    select_row(page, "Subtask 1.1.2")
    wait_paused(page)
    page.wait_for_timeout(200)
    before = shown(page)
    page.mouse.click(*zoom_point(page, 120), button="right")
    expect(page.get_by_role("menu")).to_have_attribute("aria-label", "Actions for Subtask 1.1.2")
    page.keyboard.press("Escape")
    page.keyboard.down("Control")
    page.mouse.click(*zoom_point(page, 130))
    page.keyboard.up("Control")
    if sys.platform == "darwin":  # the browser makes a Ctrl+click a right-click on a Mac only
        expect(page.get_by_role("menu")).to_have_attribute("aria-label", "Actions for Subtask 1.1.2")
        page.keyboard.press("Escape")
    else:  # elsewhere it opens nothing (an Escape now would select the episode, which plays it)
        expect(page.get_by_role("menu")).to_have_count(0)
    page.wait_for_timeout(300)
    assert shown(page) == before


def test_playback_past_the_zoom_window_pages_the_strip_to_keep_the_playhead_in_view(page: Page, server):
    open_clip(page, server, "00002")
    expect(head(page)).to_have_text("Subtask 1.1.1")
    select_row(page, "Subtask 1.2.1")  # 180-300, of Episode 1.2 [180, 300): the strip shows frames 30-450
    wait_paused(page)
    ruler = page.locator(".zruler").bounding_box()
    page.mouse.click(ruler["x"] + ruler["width"] * 0.95, ruler["y"] + 4)  # about frame 429, after every cycle
    page.wait_for_timeout(300)
    assert zph_share(page) > 0.9
    page.keyboard.press(" ")  # no subtask there: the gap plays, to the video's end, and nothing else is selected
    page.wait_for_function("() => Math.floor(document.querySelector('video').currentTime * 30) > 460", timeout=10000)
    page.keyboard.press(" ")
    page.wait_for_timeout(300)
    # In view again, so the strip turned a page past frame 450 (here the video's last page, [180, 600)).
    assert 0 <= zph_share(page) < 1
    expect(head(page)).to_have_text("Subtask 1.2.1")
    # Selecting a segment shows its window again.
    select_row(page, "Subtask 1.1.2")
    page.wait_for_timeout(300)
    strip, sel = page.locator(".zoom").bounding_box(), page.locator(".zoom .zblk.sel").bounding_box()
    assert strip["x"] <= sel["x"] and sel["x"] + sel["width"] <= strip["x"] + strip["width"]


def test_the_zoom_strip_scrolls_sideways_to_any_subtask_and_playback_does_not_snap_it_back(page: Page, server):
    open_video(page, server)
    wait_paused(page)
    url = page.url
    expect(zoom_block(page, "1.2.2")).to_have_count(0)  # 450-600, past the window
    page.mouse.move(*center(page.locator(".zoom").bounding_box()))
    page.mouse.wheel(400, 0)  # a sideways trackpad swipe
    expect(zoom_block(page, "1.2.2")).to_have_count(1)
    assert page.url == url  # the swipe did not go back or forward in the browser
    assert zph_share(page) < 0  # the playhead (frame 89) is out of view now
    page.keyboard.press(" ")  # replays Subtask 1.1.1, out of view
    page.wait_for_timeout(600)
    expect(zoom_block(page, "1.2.2")).to_have_count(1)  # the strip stayed where it was scrolled
    page.keyboard.press(" ")
    page.mouse.wheel(0, -2000)  # a mouse wheel scrolls it too, back to the start
    expect(zoom_block(page, "1.2.2")).to_have_count(0)
    zoom_block(page, "1.1.3").click()
    expect(head(page)).to_have_text("Subtask 1.1.3")


def test_hovering_a_block_names_it_by_number_and_cuts_long_descriptions(page: Page, server):
    open_video(page, server)
    expect(page.locator(".lanes .blk[title='Subtask 1.1.2 · Insert the shirt']")).to_have_count(1)
    expect(page.locator(".zoom .zblk[title='Subtask 1.1.2 · Insert the shirt']")).to_have_count(1)
    expect(page.locator(".lanes .blk[title='Episode 1.2 · Pack one shirt']")).to_have_count(1)
    page.keyboard.press("e")
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("x" * 100)
    page.keyboard.press("Enter")
    expect(page.locator(".zoom .zblk.sel")).to_have_attribute("title", "Subtask 1.1.1 · " + "x" * 79 + "…")


def test_cmd_backspace_on_an_episode_deletes_it_with_its_subtasks_and_undo_brings_all_back(page: Page, server):
    open_video(page, server)
    page.locator(".row:not(.closeout)[aria-label^='Episode 1.1,']").click()
    expect(head(page)).to_have_text("Episode 1.1")
    page.keyboard.press(f"{MOD}+Backspace")
    expect(toast(page)).to_contain_text("Deleted Episode 1.1 and its 3 subtasks")
    expect(page.locator(".row.covered")).to_have_count(4)
    expect(page.locator(".row.flagged")).to_have_count(0)  # no subtask left behind outside every episode
    page.keyboard.press("Control+z")
    expect(page.locator(".row.covered")).to_have_count(0)
    page.locator(".row:not(.closeout)[aria-label^='Episode 1.1,']").click()
    page.keyboard.press(f"{MOD}+Backspace")
    expect(page.locator(".row.covered")).to_have_count(4)
    # A brings back the episode alone, and says how to bring back its subtasks.
    row_of(page, "Pack one shirt, Deleted").click()
    page.keyboard.press("a")
    expect(toast(page)).to_have_text(re.compile(
        r"^Restored Episode 1\.1 as approved · its 3 subtasks stay deleted \(U restores each as pending\)"))
    expect(page.locator(".row.covered")).to_have_count(3)
