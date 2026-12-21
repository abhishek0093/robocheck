# Reversible decisions and the idle label (plan 2026-10-10): a rejected subtask can be found, cropped and
# restored; a restore that would overlap is blocked with the fix; U returns a decision to pending; I marks a
# span where nothing useful happens, as a label rather than a rejection.
import re

import pytest
from playwright.sync_api import Page, expect

from robocheck import reviews

from .test_review_app import open_video, select_row, sign_in, wait_paused

pytestmark = pytest.mark.e2e


def word(page: Page):
    return page.locator(".statusline .word")


def head(page: Page):
    return page.locator(".ehead")


def toast(page: Page):
    return page.locator(".toast")


def unsaved(page: Page):
    return page.locator(".unsaved .num")


def zoom_block(page: Page, label: str):
    return page.locator(".zblk", has=page.locator(".zlab .mono", has_text=re.compile(f"^{re.escape(label)}$")))


def zoom_block_of(page: Page, text: str):
    """By description, the end of its hover title ("Subtask 1.1.2 · Rejected: Insert the shirt"): a covered segment
    has no number (plan 2026-10-11 T2)."""
    return page.locator(f".zblk[title$=': {text}'], .zblk[title$=' · {text}']")


def row_of(page: Page, text: str):
    return page.locator(f".row:not(.closeout)[aria-label*='{text}']").first


def frames(page: Page) -> tuple[int, int]:
    """The selected segment's start and end, from the editor's frame fields."""
    start, end = (int(t.lstrip("f").replace(",", "")) for t in page.locator(".editor .frames .field").all_inner_texts())
    return start, end


def shown_frame(page: Page) -> int:
    return int(page.locator(".fbar .fr b").inner_text().replace(",", ""))


def open_clip(page: Page, server, clip: str):
    sign_in(page, server)
    page.locator(".video-item", has_text=clip).click()


def test_a_rejected_subtask_can_be_found_cropped_and_restored_and_then_exports(page: Page, server):
    open_video(page, server)
    select_row(page, "Subtask 1.1.2")  # frames 90-180
    wait_paused(page)
    page.keyboard.press("r")
    expect(word(page)).to_have_text("Rejected")
    expect(page.locator(".statusline")).to_contain_text("A restores it")
    raised = zoom_block_of(page, "Insert the shirt")
    expect(raised).to_have_class(re.compile(r"\braised\b"))
    assert raised.bounding_box()["height"] >= 30  # full height on top, with its handles
    expect(raised.locator(".handle")).to_have_count(2)
    expect(page.locator(".zguide")).to_have_count(0)  # nothing live overlaps it
    row = row_of(page, "Insert the shirt")
    expect(row).not_to_have_class(re.compile(r"\bcovered\b"))  # not struck through: it can still come back

    select_row(page, "Subtask 1.1.1")  # plays 0-90, pauses on frame 89
    wait_paused(page)
    page.keyboard.press("Shift+ArrowRight")  # frame 99, inside the rejected 1.1.2
    expect(zoom_block_of(page, "Insert the shirt")).to_have_class(re.compile(r"\bfull\b"))  # nothing replaced it
    assert zoom_block_of(page, "Insert the shirt").bounding_box()["height"] >= 30
    page.keyboard.press("]")  # 1.1.1 now runs over the rejected one, which becomes a thin bar
    expect(toast(page)).to_contain_text("Moved Subtask 1.1.1")
    expect(zoom_block_of(page, "Insert the shirt")).to_have_class(re.compile(r"\bthin\b"))
    expect(row).to_have_class(re.compile(r"\bcovered\b"))
    expect(row).to_have_attribute("aria-label", re.compile(r"^Subtask, Insert the shirt, Rejected"))  # no number

    row.click()
    wait_paused(page)  # its last frame, 179
    expect(page.locator(".statusline")).to_contain_text("overlaps Subtask 1.1.1")
    expect(page.locator(".zguide")).to_have_count(1)  # the crop guide over the shared frames
    page.keyboard.press("a")
    expect(page.locator(".editor .msg.err")).to_have_text(re.compile(
        r"^Would overlap Subtask 1\.1\.1, whose last frame is \d+; start this one at frame \d+ or later "
        r"\(\[ on frame \d+\)$"))
    expect(word(page)).to_have_text("Rejected")
    for _ in range(6):
        page.keyboard.press("Shift+ArrowLeft")  # frame 119, past 1.1.1's new end (frame 99)
    page.keyboard.press("[")
    expect(toast(page)).to_contain_text("Moved Subtask 1.1.2")
    expect(page.locator(".zguide")).to_have_count(0)  # cropped clear
    page.keyboard.press("a")
    expect(word(page)).to_have_text("Approved")
    expect(toast(page)).to_have_text("Restored Subtask 1.1.2 as approved · ⌘Z to undo")
    expect(page.locator(".editor .msg.err")).to_have_count(0)

    for name in ("Subtask 1.1.1", "Subtask 1.1.3", "Episode 1.1"):
        page.locator(f".row:not(.closeout)[aria-label^='{name},']").click()
        page.keyboard.press("a")
        expect(word(page)).to_have_text("Approved")
    page.keyboard.press("Control+s")
    expect(page.locator(".save-status")).to_have_text("Saved")
    rows, _ = reviews.export_rows(reviews.load(server.reviews))
    restored = [r for r in rows if r["end_frame"] == 180]
    assert len(restored) == 1 and 110 <= restored[0]["start_frame"] <= 140


def test_j_lands_on_a_standalone_rejected_subtask_and_mark_pending_undoes_a_decision(page: Page, server):
    open_video(page, server)
    page.keyboard.press("j")
    expect(head(page)).to_have_text("Subtask 1.1.2")
    page.keyboard.press("r")
    expect(word(page)).to_have_text("Rejected")
    expect(page.locator(".statusline")).to_contain_text("A restores it")
    page.keyboard.press("k")
    expect(head(page)).to_have_text("Subtask 1.1.1")
    page.keyboard.press("j")  # the walk still visits it, so it can be restored
    expect(head(page)).to_have_text("Subtask 1.1.2")
    mark = page.get_by_role("button", name=re.compile("Mark pending"))
    mark.click()
    expect(word(page)).to_have_text("Pending")
    expect(toast(page)).to_have_text("Restored Subtask 1.1.2 as pending · ⌘Z to undo")
    expect(mark).to_be_visible()  # still there, so the buttons don't move under the cursor
    expect(mark).to_have_attribute("aria-disabled", "true")
    expect(unsaved(page)).to_have_text("2")
    page.keyboard.press("u")  # already pending: sends nothing
    mark.click(force=True)  # nor does the button; Playwright skips aria-disabled buttons without force
    page.wait_for_timeout(300)
    expect(unsaved(page)).to_have_text("2")
    page.keyboard.press("a")
    expect(unsaved(page)).to_have_text("3")
    page.keyboard.press("u")
    expect(word(page)).to_have_text("Pending")
    expect(mark).to_have_attribute("aria-disabled", "true")


def test_a_double_a_on_a_rejected_segment_is_one_change(page: Page, server):
    open_video(page, server)
    page.keyboard.press("r")
    expect(word(page)).to_have_text("Rejected")
    answers = []
    page.on("response", lambda r: answers.append(r) if r.url.endswith("/apply") else None)
    # Both presses in one tick, so the second goes to the server before the first answer arrives; the server
    # answers it changed: false, which adds no undo step and no toast (ENG-10).
    page.evaluate("() => { for (let i = 0; i < 2; i++) window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a' })) }")
    expect(word(page)).to_have_text("Approved")
    expect(toast(page)).to_have_text("Restored Subtask 1.1.1 as approved · ⌘Z to undo")
    page.wait_for_timeout(500)
    assert [r.json()["changed"] for r in answers] == [True, False]
    expect(unsaved(page)).to_have_text("2")
    page.keyboard.press("Control+z")
    expect(word(page)).to_have_text("Rejected")


def test_idle_goes_in_the_episode_at_the_playhead_or_outside_cycles_but_not_in_a_cycle_gap(page: Page, server):
    open_clip(page, server, "00002")
    expect(head(page)).to_have_text("Subtask 1.1.1")
    wait_paused(page)  # 0-50 played to its last frame, 49
    page.keyboard.press("Shift+ArrowRight")  # frame 59: the gap inside Episode 1.1
    page.keyboard.press("i")
    expect(head(page)).to_have_text("Idle subtask 1.1.2")  # the new idle subtask
    expect(word(page)).to_have_text("Approved")
    expect(page.locator(".statusline .idle-tag")).to_have_text("Idle")
    expect(page.locator(".editor")).to_contain_text("A pause, not a step: export skips it.")
    row = page.locator(".row[aria-label^='Idle subtask 1.1.2,']")
    expect(row).to_have_attribute("aria-label", "Idle subtask 1.1.2, Approved")
    expect(row.locator(".idle-tag")).to_have_text("Idle")
    expect(row.locator(".rtext")).to_have_count(0)  # its text is just "Idle"
    lane_block = page.locator(".lanes .blk.idle")
    expect(lane_block).to_have_count(1)
    expect(lane_block).to_have_attribute("aria-label", "Idle")
    expect(page.locator(".zblk.idle .zidle")).to_have_text("Idle")
    # Dark stage-well dots on the approved green fill (design DS-1).
    well = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--stage-well').trim()")
    rgb = "rgb({}, {}, {})".format(*(int(well[i:i + 2], 16) for i in (1, 3, 5)))
    for block in (lane_block, page.locator(".zblk.idle")):
        assert rgb in block.evaluate("el => getComputedStyle(el, '::after').backgroundImage")
    expect(page.locator(".legend")).to_contain_text("Idle")

    select_row(page, "Subtask 1.1.3")  # 80-120, pauses on frame 119
    wait_paused(page)
    page.keyboard.press("Shift+ArrowRight")  # frame 129: inside the cycle, between its episodes
    page.keyboard.press("i")
    expect(toast(page)).to_have_text("Nothing to mark: time between episodes already counts as no task")
    expect(page.locator(".editor .msg.err")).to_have_count(0)  # a playhead refusal is not about the selection

    select_row(page, "Subtask 1.2.1")  # 180-300, pauses on frame 299
    wait_paused(page)
    page.keyboard.press("Shift+ArrowRight")  # frame 309: after every cycle
    page.keyboard.press("i")
    expect(head(page)).to_have_text("Idle other 1")
    expect(page.locator(".statusline .idle-tag")).to_have_text("Idle")


def test_mark_this_span_idle_takes_a_rejected_predictions_frames_while_i_stays_at_the_playhead(page: Page, server):
    open_clip(page, server, "00002")
    expect(head(page)).to_have_text("Subtask 1.1.1")  # frames 0-50
    wait_paused(page)
    page.keyboard.press("Shift+I")  # only a rejected span converts
    expect(page.locator(".editor .msg.err")).to_have_text("Reject it first; then Shift+I marks its span idle")
    page.keyboard.press("r")
    page.keyboard.press("ArrowRight")  # off its last frame (49) into the gap, so the idle step leaves 1.1.1 alone
    expect(page.locator(".fbar .fr b")).to_have_text("50")
    at = shown_frame(page)
    page.keyboard.press("i")  # a rejected selection doesn't change what I does (ENG-7)
    expect(head(page)).to_have_text(re.compile("^Idle subtask"))
    assert frames(page)[0] == at

    select_row(page, "Subtask 1.1.1")
    expect(page.get_by_role("button", name=re.compile("Mark this span idle"))).to_be_visible()
    page.keyboard.press("Shift+I")
    expect(head(page)).to_have_text(re.compile("^Idle subtask"))
    expect(word(page)).to_have_text("Approved")
    assert frames(page) == (0, 50)
    expect(toast(page)).to_have_text("Marked the span of Subtask 1.1.1 idle · ⌘Z to undo")

    page.keyboard.press("Control+z")
    select_row(page, "Subtask 1.1.1")
    page.get_by_role("button", name=re.compile("Mark this span idle")).click()
    expect(head(page)).to_have_text(re.compile("^Idle subtask"))
    assert frames(page) == (0, 50)

    page.locator(".row:not(.closeout)[aria-label^='Episode 1.1,']").click()
    page.keyboard.press("Shift+I")
    expect(page.locator(".editor .msg.err")).to_have_text("Idle can only mark a subtask or an other segment")


def test_the_empty_outline_marks_idle_at_the_playhead(page: Page, server):
    open_clip(page, server, "00003")
    expect(page.locator(".outline .empty")).to_contain_text("No predictions yet")
    page.get_by_role("button", name=re.compile("Mark idle at playhead")).click()
    expect(head(page)).to_have_text("Idle other 1")
    expect(page.locator(".row[aria-label='Idle other 1, Approved']")).to_have_count(1)


def test_a_refused_add_at_the_playhead_shows_in_the_toast(page: Page, server):
    open_video(page, server)
    wait_paused(page)  # Subtask 1.1.1 (0-90) paused on frame 89
    page.keyboard.press("Shift+ArrowRight")  # frame 99, inside Subtask 1.1.2
    page.keyboard.press("+")  # never cuts a subtask other than the selection (plan C1)
    expect(toast(page)).to_have_text("The playhead is in Subtask 1.1.2; select it to insert there")
    expect(page.locator(".editor .msg.err")).to_have_count(0)


@pytest.mark.parametrize("width", [1280, 1440])
def test_the_editor_actions_frame_bar_and_legend_fit_on_their_lines(page: Page, server, width):
    page.set_viewport_size({"width": width, "height": 800})
    open_video(page, server)
    mark = page.get_by_role("button", name=re.compile("Mark pending"))
    expect(mark).to_be_visible()
    expect(mark).to_have_attribute("aria-disabled", "true")
    page.keyboard.press("r")
    expect(page.get_by_role("button", name=re.compile("Mark this span idle"))).to_be_visible()
    for el in (*page.locator(".editor .actions").all(), page.locator(".fbar"), page.locator(".legend")):
        assert el.evaluate("el => el.scrollWidth <= el.clientWidth"), el
    hint = page.locator(".fbar .hint")
    expect(hint).to_contain_text("idle")
    assert hint.bounding_box()["height"] <= 24  # one line


def test_pending_and_idle_keys_are_paused_while_the_server_is_down(page: Page, server):
    open_video(page, server)
    page.keyboard.press("a")
    expect(word(page)).to_have_text("Approved")
    server.live.stop()
    page.keyboard.press("r")
    banner = page.locator(".banner")
    expect(banner).to_contain_text("server not responding")
    page.keyboard.press("u")  # paused: nothing is queued behind the failure
    page.keyboard.press("i")
    server.live.start()
    banner.get_by_role("button", name="Retry").click()
    expect(banner).to_have_count(0)
    expect(word(page)).to_have_text("Rejected")
    expect(page.locator(".lanes .blk.idle")).to_have_count(0)


# Regression: QA 2026-12-20 — approving every subtask left the episode pending, so its approved steps never exported.
# Deciding the last open subtask (approved or rejected) now approves the episode; one undo reverts both.
def test_deciding_an_episodes_last_open_subtask_approves_it_and_one_undo_reverts_both(page: Page, server):
    open_video(page, server)
    episode = page.locator(".row:not(.closeout)[aria-label^='Episode 1.2,']")
    select_row(page, "Subtask 1.2.1")
    page.keyboard.press("a")
    expect(toast(page)).to_have_text("Approved Subtask 1.2.1 · ⌘Z to undo")
    expect(episode).to_have_attribute("aria-label", re.compile(r", Pending$"))
    select_row(page, "Subtask 1.2.2")
    page.keyboard.press("r")
    expect(toast(page)).to_have_text("Rejected Subtask 1.2.2 · Episode 1.2 approved: every subtask decided · ⌘Z to undo")
    expect(episode).to_have_attribute("aria-label", re.compile(r", Approved$"))
    page.keyboard.press("Control+z")
    expect(toast(page)).to_have_text("Undid: Rejected Subtask 1.2.2 · Episode 1.2 approved: every subtask decided")
    expect(episode).to_have_attribute("aria-label", re.compile(r", Pending$"))
    expect(row_of(page, "Subtask 1.2.2")).to_have_class(re.compile(r"\bpending\b"))
