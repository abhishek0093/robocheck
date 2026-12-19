# Regressions from the 2026-10-10 investigation: collapsing the selection's episode did nothing, play/pause had
# no button, and the playhead could only move by frame steps or by selecting a segment.
import re

import pytest
from playwright.sync_api import Page, expect

from .test_decisions import open_clip
from .test_review_app import open_video, wait_paused
from .test_structure import frames, head, panel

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


def test_a_click_on_the_zoom_ruler_or_a_lane_gap_moves_the_playhead_and_space_plays_from_there(page: Page, server):
    open_video(page, server)
    wait_paused(page)  # Subtask 1.1.1 (frames 0-90) paused at its padded end, frame 105
    # The zoom strip shows Episode 1.1 +-5 s: frames 0-450. A click on its ruler seeks without selecting.
    ruler = page.locator(".zruler")
    box = ruler.bounding_box()
    ruler.click(position={"x": box["width"] * 0.8, "y": 6})
    expect(page.locator(".fbar .fr b")).to_have_text("360")
    expect(page.locator(".ehead")).to_have_text("Subtask 1.1.1")
    # Space plays from there instead of jumping back to the segment, and selects the subtask it plays.
    page.keyboard.press(" ")
    page.wait_for_timeout(800)
    assert frame_shown(page) > 360
    expect(page.locator(".ehead")).to_have_text("Subtask 1.2.1")
    page.keyboard.press(" ")
    # A lane click between blocks (the track's top edge) seeks; a click on a block still selects it.
    track = page.locator(".lanes .track").nth(0)
    box = track.bounding_box()
    track.click(position={"x": box["width"] * 0.5, "y": 1})
    expect(page.locator(".fbar .fr b")).to_have_text("300")
    page.locator(".zblk", has_text="1.2.2").click()
    expect(page.locator(".ehead")).to_have_text("Subtask 1.2.2")


def test_space_after_stepping_past_the_end_plays_the_next_subtask_but_replays_at_the_end(page: Page, server):
    open_video(page, server)
    wait_paused(page)  # frame 89, the last frame of Subtask 1.1.1
    page.wait_for_timeout(300)
    stepped = frame_shown(page) + 50
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")
    expect(page.locator(".fbar .fr b")).to_have_text(str(stepped))
    page.keyboard.press(" ")
    page.wait_for_timeout(500)
    assert frame_shown(page) > stepped  # before the fix Space jumped back to frame 0
    expect(page.locator(".ehead")).to_have_text("Subtask 1.1.2")  # frame 139 is in 1.1.2, which now plays
    page.keyboard.press(" ")
    page.locator(".row[aria-label^='Subtask 1.1.1,']").click()  # selecting again plays the segment
    wait_paused(page)
    page.keyboard.press(" ")  # at the padded end, not moved: replay from the start
    page.wait_for_timeout(200)
    assert frame_shown(page) < 30


def test_the_frame_counter_stays_on_one_line_while_playing_in_the_smallest_window(page: Page, server):
    """Regression (QA 2026-12-19, ISSUE-002): at 1280 px the counter wrapped onto two lines once the button read
    Pause, spilling out of the 32px frame bar. The counter keeps its line; the key hints give way."""
    page.set_viewport_size({"width": 1280, "height": 800})  # the app's minimum (DESIGN.md Layout)
    open_video(page, server)
    page.locator(".row[aria-label^='Subtask 1.1.3,']").click()  # 180-300: three-digit frames while it plays
    expect(page.locator(".fbar .play")).to_contain_text("Pause")
    assert page.locator(".fbar .fr").bounding_box()["height"] <= 20  # one 20px line
    assert page.locator(".fbar").bounding_box()["height"] == 32


def test_playback_from_outside_the_selection_selects_what_it_plays_and_stops_at_its_end(page: Page, server):
    """Regression (QA 2026-12-19, ISSUE-001): after → past a subtask's end, Space played on through the next subtasks
    while the editor, the outline and the lane outline stayed on the old one. Playback from outside the selection now
    selects the subtask under the playhead and stops at its end, as a click on it does. While paused, steps keep
    the selection, so ] can still pull its end into the next subtask."""
    open_video(page, server)
    wait_paused(page)  # Subtask 1.1.1 (0-90) paused on frame 89
    page.keyboard.press("ArrowRight")
    expect(page.locator(".fbar .fr b")).to_have_text("90")  # the first frame of 1.1.2
    expect(head(page)).to_have_text("Subtask 1.1.1")  # paused: the selection stays
    page.keyboard.press(" ")
    expect(head(page)).to_have_text("Subtask 1.1.2")
    expect(page.locator("#desc")).to_have_value("Insert the shirt")
    expect(page.locator(".row.selected:not(.closeout)")).to_have_attribute("aria-label", re.compile(r"^Subtask 1\.1\.2,"))
    assert frames(page) == (90, 180)
    wait_paused(page)
    assert frame_shown(page) == 179  # its own last frame, not on into 1.1.3
    # Back before the selection's start: the subtask there plays and is selected.
    for _ in range(10):
        page.keyboard.press("Shift+ArrowLeft")  # frame 79, inside 1.1.1
    expect(head(page)).to_have_text("Subtask 1.1.2")
    page.locator("video").click()  # the video and the Play button play like Space
    expect(head(page)).to_have_text("Subtask 1.1.1")
    wait_paused(page)
    assert frame_shown(page) == 89


def test_space_in_a_gap_plays_the_gap_and_pauses_before_the_next_subtask(page: Page, server):
    """Regression (QA 2026-12-19, ISSUE-001): from a gap, Space played on into the next subtask with the editor still
    on the selected one. It plays the gap and pauses on its last frame; a gap has nothing to select."""
    open_clip(page, server, "00002")  # Subtask 1.1.1 (0-50), a gap to 80, then 1.1.2 (80-120)
    wait_paused(page)  # 49
    for _ in range(10):
        page.keyboard.press("ArrowRight")  # frame 59, in the gap
    page.keyboard.press(" ")
    page.wait_for_function("() => !document.querySelector('video').paused")
    wait_paused(page)
    assert frame_shown(page) == 79
    expect(head(page)).to_have_text("Subtask 1.1.1")


def test_space_in_the_new_subtask_panel_plays_on_without_selecting_what_it_plays(page: Page, server):
    """While the New subtask panel is open, Space plays the marked span, or on freely until one is marked: playback
    from outside the selection selects nothing there."""
    open_video(page, server)
    wait_paused(page)  # 89
    page.get_by_role("button", name="Add a step below").click()  # 1.1.1 and 1.1.2 touch: nothing is marked
    expect(panel(page)).to_be_visible()
    page.keyboard.press("Shift+ArrowRight")  # frame 99, inside 1.1.2
    page.keyboard.press(" ")
    page.wait_for_function("() => Math.floor(document.querySelector('video').currentTime * 30) > 185")  # on into 1.1.3
    page.keyboard.press(" ")
    expect(panel(page)).to_have_attribute("aria-label", "New subtask in Episode 1.1")
    page.keyboard.press("Escape")
    expect(head(page)).to_have_text("Subtask 1.1.1")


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
