# Regressions from the 2026-10-10 investigation: collapsing the selection's episode did nothing, play/pause had
# no button, and the playhead could only move by frame steps or by selecting a segment.
import re

import pytest
from playwright.sync_api import Page, expect

from .test_decisions import open_clip
from .test_review_app import open_video, wait_paused

pytestmark = pytest.mark.e2e


def episode_row(page: Page, label: str):
    return page.locator(f".row:not(.closeout)[aria-label^='Episode {label},']")


def frame_shown(page: Page) -> int:
    return int(page.locator(".fbar .fr b").inner_text().replace(",", ""))


def test_collapsing_the_episode_that_holds_the_selection_collapses_and_selects_it(page: Page, server):
    open_video(page, server)  # Subtask 1.1.1 is selected
    # An episode with nothing selected inside just collapses.
    episode_row(page, "1.2").get_by_role("button", name="Collapse").click()
    expect(episode_row(page, "1.2")).to_have_attribute("aria-expanded", "false")
    expect(page.locator(".ehead")).to_have_text("Subtask 1.1.1")
    # The selection's own episode collapses too, and becomes the selection.
    episode_row(page, "1.1").get_by_role("button", name="Collapse").click()
    expect(episode_row(page, "1.1")).to_have_attribute("aria-expanded", "false")
    expect(episode_row(page, "1.1")).to_have_attribute("aria-selected", "true")
    expect(page.locator(".ehead")).to_have_text("Episode 1.1")
    expect(page.locator(".row[aria-label^='Subtask 1.1.1,']")).to_have_count(0)


def test_play_button_and_a_click_on_the_video_play_and_pause(page: Page, server):
    open_video(page, server)
    wait_paused(page)  # Subtask 1.1.1 played to its padded end
    play = page.locator(".fbar .play")
    expect(play).to_contain_text("Play")
    play.click()  # at the end, play replays the segment from 1 s before it (here 0)
    expect(play).to_contain_text("Pause")
    assert page.evaluate("document.querySelector('video').currentTime") < 1.0
    page.keyboard.press(" ")  # Space after clicking the button toggles once, not twice
    expect(play).to_contain_text("Play")
    page.wait_for_timeout(300)
    assert page.evaluate("document.querySelector('video').paused")
    page.locator("video").click()
    expect(play).to_contain_text("Pause")
    page.locator("video").click()
    expect(play).to_contain_text("Play")


def test_a_click_on_the_zoom_ruler_or_a_lane_gap_moves_the_playhead_and_space_plays_on(page: Page, server):
    open_video(page, server)
    wait_paused(page)  # Subtask 1.1.1 (frames 0-90) paused at its padded end, frame 105
    # The zoom strip shows Episode 1.1 +-5 s: frames 0-450. A click on its ruler seeks without selecting.
    ruler = page.locator(".zruler")
    box = ruler.bounding_box()
    ruler.click(position={"x": box["width"] * 0.8, "y": 6})
    expect(page.locator(".fbar .fr b")).to_have_text("360")
    expect(page.locator(".ehead")).to_have_text("Subtask 1.1.1")
    # Space plays on from there instead of jumping back to the segment.
    page.keyboard.press(" ")
    page.wait_for_timeout(800)
    assert frame_shown(page) > 360
    page.keyboard.press(" ")
    # A lane click between blocks (the track's top edge) seeks; a click on a block still selects it.
    track = page.locator(".lanes .track").nth(0)
    box = track.bounding_box()
    track.click(position={"x": box["width"] * 0.5, "y": 1})
    expect(page.locator(".fbar .fr b")).to_have_text("300")
    page.locator(".zblk", has_text="1.1.2").click()
    expect(page.locator(".ehead")).to_have_text("Subtask 1.1.2")


def test_space_after_stepping_past_the_end_plays_on_but_replays_at_the_end(page: Page, server):
    open_video(page, server)
    wait_paused(page)  # about frame 105, the padded end of Subtask 1.1.1
    page.wait_for_timeout(300)
    stepped = frame_shown(page) + 50
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")
    expect(page.locator(".fbar .fr b")).to_have_text(str(stepped))
    page.keyboard.press(" ")
    page.wait_for_timeout(500)
    assert frame_shown(page) > stepped  # before the fix Space jumped back to frame 0
    page.keyboard.press(" ")
    page.locator(".row[aria-label^='Subtask 1.1.1,']").click()  # selecting again plays the segment
    wait_paused(page)
    page.keyboard.press(" ")  # at the padded end, not moved: replay from the start
    page.wait_for_timeout(200)
    assert frame_shown(page) < 30


def test_a_segment_ending_at_frame_50_pauses_on_its_last_frame_49(page: Page, server):
    """Regression (pre-publish review C5): the player reports frame times rounded to microseconds, which the end
    check read as the frame before, so about one segment in three (here vid_00002's Subtask 1.1.1, [0, 50)) played
    on and paused on the next segment's first frame; ] there then moved the end one frame late."""
    open_clip(page, server, "00002")
    expect(page.locator(".ehead")).to_have_text("Subtask 1.1.1")
    wait_paused(page)
    expect(page.locator(".fbar .fr b")).to_have_text("49")
    page.keyboard.press("]")  # its end is already after frame 49: nothing changes
    page.wait_for_timeout(300)
    expect(page.get_by_text(re.compile("unsaved change"))).to_have_count(0)
