# Insert, merge and delete from the side panels, with shared boundaries (plan 2026-10-11). The synthetic clip's
# Episode 1.1 holds Subtask 1.1.1 "Pick up a polybag" (0-90), 1.1.2 "Insert the shirt" (90-180) and 1.1.3
# "Seal the bag" (180-300), touching one another.
import re

import pytest
from playwright.sync_api import Page, expect

from roboreview import reviews

from .test_review_app import open_video, select_row, wait_paused

pytestmark = pytest.mark.e2e

MOD = "Meta"  # Playwright's Chromium on macOS; ⌘⌫ and Ctrl+⌫ both delete


def head(page: Page):
    return page.locator(".ehead")


def word(page: Page):
    return page.locator(".statusline .word")


def toast(page: Page):
    return page.locator(".toast")


def frames(page: Page) -> tuple[int, int]:
    start, end = (int(t.lstrip("f").replace(",", "")) for t in page.locator(".editor .frames .field").all_inner_texts())
    return start, end


def row_of(page: Page, text: str):
    return page.locator(f".row:not(.closeout)[aria-label*='{text}']").first


def menu(page: Page):
    return page.get_by_role("menu")


def panel(page: Page):
    return page.get_by_role("dialog")


def facts(page: Page):
    return panel(page).locator(".ip-facts")


def test_the_founders_story_mark_the_missed_step_in_the_panel_and_add_it(page: Page, server):
    """Plan 2026-10-11 #1: Add below opens the New subtask panel; nothing is cut until the reviewer marks the span,
    and one Add (one undo step) adds the step and trims only what it covers."""
    open_video(page, server)  # Subtask 1.1.1 selected
    wait_paused(page)  # on its last frame, 89
    page.keyboard.press("Shift+F10")
    expect(menu(page).get_by_role("menuitem")).to_have_text(
        ["Add subtask above", "Add subtask below", "Merge with next · 1.1.2M", "Delete⌘⌫"])
    menu(page).get_by_role("menuitem", name="Add subtask below").click()
    expect(panel(page)).to_have_attribute("aria-label", "New subtask in Episode 1.1")
    expect(facts(page)).to_have_text(re.compile("^Mark the new step"))  # 1.1.1 and 1.1.2 touch: nothing is marked
    add = panel(page).get_by_role("button", name=re.compile("^Add subtask"))
    expect(add).to_have_attribute("aria-disabled", "true")
    expect(page.locator("nav.outline")).to_have_js_property("inert", True)
    for _ in range(3):
        page.keyboard.press("Shift+ArrowLeft")  # frame 59
    page.keyboard.press("[")
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")  # frame 109
    page.keyboard.press("]")
    expect(facts(page)).to_have_text(re.compile(r"Start f59\s*End f110\s*1\.70 s\s*Cuts 1\.03 s from 1\.1\.1 · 0\.67 s from 1\.1\.2"))
    page.keyboard.press("e")
    page.keyboard.type("Fold the sealing")
    page.keyboard.press("Enter")
    expect(panel(page)).to_have_count(0)
    expect(toast(page)).to_have_text(
        "Added Subtask 1.1.2 · 1.1.1 now ends at f59 · 1.1.3 now starts at f110 · 'Insert the shirt' is now 1.1.3 · ⌘Z to undo")
    expect(head(page)).to_have_text("Subtask 1.1.2")
    expect(page.locator("#desc")).to_have_value("Fold the sealing")
    assert frames(page) == (59, 110)
    page.keyboard.press("Control+z")  # one undo takes back the step and both trims
    expect(row_of(page, "Fold the sealing")).to_have_count(0)
    select_row(page, "Subtask 1.1.1")
    assert frames(page) == (0, 90)


def test_a_mark_that_leaves_a_neighbour_no_frame_is_refused_in_the_panel_and_esc_changes_nothing(page: Page, server):
    open_video(page, server)
    wait_paused(page)
    page.get_by_role("button", name="Add a step below").click()
    expect(panel(page)).to_be_visible()
    for _ in range(9):
        page.keyboard.press("Shift+ArrowLeft")  # frame 0, 1.1.1's first frame
    page.keyboard.press("[")
    expect(panel(page).locator(".msg")).to_have_text("Subtask 1.1.1 must keep at least one frame; merge them instead (M)")
    page.keyboard.press("Enter")  # nothing marked: Add says so instead of sending anything
    expect(panel(page).locator(".msg")).to_have_text("Mark the new step first: [ on its first frame, ] after its last")
    page.keyboard.press("Escape")
    expect(panel(page)).to_have_count(0)
    expect(page.get_by_text(re.compile("unsaved change"))).to_have_count(0)
    expect(head(page)).to_have_text("Subtask 1.1.1")
    assert frames(page) == (0, 90)


def test_enter_on_the_panels_cancel_cancels_and_focus_returns_to_the_row(page: Page, server):
    """Regression (pre-publish review C4): the window's Enter shortcut ran before the focused button, so Enter on
    Cancel added the marked step. Closing the panel also left focus on nothing; it now returns to the row."""
    open_video(page, server)
    wait_paused(page)
    page.get_by_role("button", name="Add a step below").click()
    expect(panel(page)).to_be_visible()
    for _ in range(3):
        page.keyboard.press("Shift+ArrowLeft")
    page.keyboard.press("[")
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("]")
    expect(facts(page)).to_have_text(re.compile(r"^Start f59"))
    cancel = panel(page).get_by_role("button", name=re.compile("^Cancel"))
    for _ in range(6):  # real Tab presses, so the button has :focus-visible as it would for a person
        if cancel.evaluate("b => b === document.activeElement"):
            break
        page.keyboard.press("Tab")
    expect(cancel).to_be_focused()
    page.keyboard.press("Enter")
    expect(panel(page)).to_have_count(0)
    expect(page.get_by_text(re.compile("unsaved change"))).to_have_count(0)
    expect(page.locator(".row.selected:not(.closeout)")).to_be_focused()


def test_space_after_clicking_a_button_with_the_mouse_still_plays(page: Page, server):
    """Enter and Space go to a button only when it was reached with the keyboard: after a mouse click on a
    tabbable button (here the Subtasks chip), Space keeps playing and pausing the video."""
    open_video(page, server)
    wait_paused(page)
    page.get_by_role("button", name="Subtasks", exact=True).click()
    page.keyboard.press(" ")
    page.wait_for_function("() => !document.querySelector('video').paused")


def test_plus_opens_the_panel_from_the_playhead_and_never_cuts_the_next_subtask(page: Page, server):
    open_video(page, server)
    select_row(page, "Subtask 1.1.2")  # 90-180, pauses on frame 179
    wait_paused(page)
    page.keyboard.press("Shift+ArrowRight")  # frame 189, inside 1.1.3
    page.keyboard.press("+")
    expect(toast(page)).to_have_text("The playhead is in Subtask 1.1.3; select it to insert there")
    expect(panel(page)).to_have_count(0)
    for _ in range(3):
        page.keyboard.press("Shift+ArrowLeft")  # back inside the selection, frame 159
    page.keyboard.press("+")
    expect(facts(page)).to_have_text(re.compile(r"Start f159\s*End f180"))  # from the playhead to the end of 1.1.2
    page.keyboard.press("Enter")
    expect(toast(page)).to_have_text(
        "Added Subtask 1.1.3 · 1.1.2 now ends at f159 · 'Seal the bag' is now 1.1.4 · ⌘Z to undo")
    expect(page.locator("#desc")).to_be_focused()  # unnamed: name it next
    page.keyboard.press("Escape")
    expect(page.locator("#desc")).not_to_be_focused()
    page.keyboard.press("a")  # an unnamed step can't be approved
    expect(page.locator(".editor .msg.err")).to_have_text("Describe it first (E)")


def test_merge_with_next_and_export_one_row(page: Page, server):
    open_video(page, server)
    page.keyboard.press("m")  # Subtask 1.1.1 + 1.1.2
    expect(toast(page)).to_have_text(
        "Merged Subtask 1.1.1 and Subtask 1.1.2 into Subtask 1.1.1 · 'Seal the bag' is now 1.1.2 · ⌘Z to undo")
    expect(head(page)).to_have_text("Subtask 1.1.1")
    assert frames(page) == (0, 180)
    expect(page.locator("#desc")).to_have_value("Pick up a polybag; Insert the shirt")
    expect(row_of(page, "Insert the shirt, Rejected")).to_have_class(re.compile(r"\bcovered\b"))
    for name in ("Subtask 1.1.1", "Subtask 1.1.2"):
        page.locator(f".row:not(.closeout)[aria-label^='{name},']").click()
        page.keyboard.press("a")
        expect(word(page)).to_have_text("Approved")
    page.locator(".row.closeout").first.click()  # the close-out row: 2/2 decided, the merged originals left out
    expect(page.locator(".row.closeout").first).to_contain_text("2/2 decided")
    page.keyboard.press("a")
    page.keyboard.press("Control+s")
    expect(page.locator(".save-status")).to_have_text("Saved")
    rows, _ = reviews.export_rows(reviews.load(server.reviews))
    assert [(r["start_frame"], r["end_frame"]) for r in rows if r["end_frame"] <= 300] == [(0, 180), (180, 300)]


def test_delete_with_cmd_backspace_moves_on_and_undo_or_a_brings_it_back(page: Page, server):
    open_video(page, server)
    select_row(page, "Subtask 1.1.2")
    page.keyboard.press("Backspace")  # a bare Backspace never deletes
    page.wait_for_timeout(300)
    expect(word(page)).to_have_text("Pending")
    page.keyboard.press(f"{MOD}+Backspace")
    expect(toast(page)).to_have_text("Deleted Subtask 1.1.2 · 'Seal the bag' is now 1.1.2 · ⌘Z to undo")
    expect(page.locator("#desc")).to_have_value("Seal the bag")  # the selection moved on along the walk
    gone = row_of(page, "Insert the shirt")
    expect(gone).to_have_attribute("aria-label", "Subtask, Insert the shirt, Deleted")
    expect(gone).to_have_class(re.compile(r"\bcovered\b"))
    page.keyboard.press("Control+z")
    expect(page.locator("#desc")).to_have_value("Insert the shirt")  # undo reselects what it acted on
    expect(word(page)).to_have_text("Pending")
    page.keyboard.press(f"{MOD}+Backspace")
    gone.click()
    expect(word(page)).to_have_text("Deleted")
    expect(page.locator(".statusline")).to_contain_text("A restores it")
    page.keyboard.press("a")
    expect(toast(page)).to_have_text("Restored Subtask 1.1.2 as approved · ⌘Z to undo")


def test_the_row_menu_keyboard_model_and_its_disabled_merge_on_the_last_row(page: Page, server):
    open_video(page, server)
    select_row(page, "Subtask 1.1.3")  # the last subtask of Episode 1.1
    row = page.locator(".row:not(.closeout)[aria-label^='Subtask 1.1.3,']")
    row.get_by_role("button", name=re.compile("Actions for")).click()
    merge = menu(page).get_by_role("menuitem", name=re.compile("Merge with next"))
    expect(merge).to_have_attribute("aria-disabled", "true")
    expect(merge).to_have_attribute("title", "Last in Episode 1.1")
    page.keyboard.press("Escape")
    expect(menu(page)).to_have_count(0)
    expect(row).to_be_focused()  # focus returns to the row that opened it
    page.keyboard.press("Shift+F10")
    page.keyboard.press("End")
    expect(menu(page).get_by_role("menuitem", name=re.compile("Delete"))).to_be_focused()
    page.keyboard.press("Escape")
    expect(head(page)).to_have_text("Subtask 1.1.3")  # Escape never reached the tree's "go to parent"
    row.click(button="right")
    expect(menu(page)).to_be_visible()


def test_the_key_list_explains_the_statuses_and_still_closes_at_800px(page: Page, server):
    page.set_viewport_size({"width": 1280, "height": 800})
    open_video(page, server)
    page.keyboard.press("?")
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("Statuses")
    expect(dialog).to_contain_text("Not a real step")
    expect(dialog).to_contain_text("docs/reviewer-guide.md")
    close = dialog.get_by_role("button", name="Close")
    box = close.bounding_box()
    assert box and box["y"] + box["height"] <= 800


def test_shift_f10_opens_no_menu_on_rows_without_one(page: Page, server):
    """Regression (self-review 2026-10-11): Shift+F10 opened a menu on any selected row, including an episode with
    subtasks and a cycle, whose items then acted on the wrong level."""
    open_video(page, server)
    for name in ("Episode 1.1", "Cycle 1"):
        page.locator(f".row:not(.closeout)[aria-label^='{name},']").click()
        page.keyboard.press("Shift+F10")
        page.wait_for_timeout(200)
        expect(menu(page)).to_have_count(0)



def test_hide_deleted_leaves_deleted_rows_out_of_the_outline_and_is_remembered(page: Page, server):
    """Investigation 2026-10-11: deleted rows cluttered the outline; Hide deleted takes them out of the list only."""
    open_video(page, server)
    expect(page.get_by_role("button", name=re.compile("deleted"))).to_have_count(0)  # nothing deleted, no toggle
    select_row(page, "Subtask 1.1.2")
    page.keyboard.press(f"{MOD}+Backspace")
    gone = page.locator(".row[aria-label='Subtask, Insert the shirt, Deleted']")  # 1.2.2 has the same text
    expect(gone).to_have_count(1)
    page.get_by_role("button", name="Hide deleted (1)").click()
    expect(gone).to_have_count(0)
    page.keyboard.press("Control+s")
    expect(page.locator(".save-status")).to_have_text("Saved")
    page.reload()
    page.locator(".video-item", has_text="00000").click()
    expect(head(page)).to_have_text(re.compile("^Subtask"))
    expect(gone).to_have_count(0)  # still hidden after a reload
    page.get_by_role("button", name="Show deleted (1)").click()
    expect(gone).to_have_count(1)
    assert any(s.review.deleted for s in reviews.load(server.reviews).segments)  # it never left the file
