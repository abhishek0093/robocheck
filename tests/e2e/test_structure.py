# Insert, merge and delete from the side panels, with shared boundaries (plan 2026-10-11). The synthetic clip's
# Episode 1.1 holds Subtask 1.1.1 "Pick up a polybag" (0-90), 1.1.2 "Insert the shirt" (90-180) and 1.1.3
# "Seal the bag" (180-300), touching one another.
import re

import pytest
from playwright.sync_api import Page, expect

from egoreview import reviews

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


def test_the_founders_story_add_a_missed_step_below_name_it_and_push_its_end(page: Page, server):
    open_video(page, server)  # Subtask 1.1.1 selected
    wait_paused(page)
    page.keyboard.press("Shift+F10")
    expect(menu(page)).to_be_visible()
    expect(menu(page).get_by_role("menuitem")).to_have_text(
        ["Add subtask above", "Add subtask below", "Merge with next · 1.1.2M", "Delete⌘⌫"])
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")  # Add subtask below: 1.1.1 is 3 s long, so the new step takes its second half
    expect(head(page)).to_have_text("Subtask 1.1.2")
    expect(toast(page)).to_have_text(
        "Inserted Subtask 1.1.2 · 1.1.1 now ends at f45 · 'Insert the shirt' is now 1.1.3 · ⌘Z to undo")
    expect(page.locator("#desc")).to_be_focused()  # from the mouse/menu: name it straight away
    page.keyboard.type("Fold the sealing and pack the bag opening")
    page.keyboard.press("Enter")
    expect(toast(page)).to_contain_text("Edited the text of Subtask 1.1.2")
    assert frames(page) == (45, 90)
    wait_paused(page)  # the new step played to its padded end, near frame 105, inside 1.1.3
    page.keyboard.press("]")  # pushes "Insert the shirt" instead of refusing the overlap
    expect(toast(page)).to_have_text(re.compile(r"^Moved Subtask 1\.1\.2 · 1\.1\.3 now starts at f\d+ · ⌘Z to undo$"))
    start, end = frames(page)
    assert start == 45 and 95 <= end <= 115
    page.keyboard.press("a")
    expect(word(page)).to_have_text("Approved")


def test_plus_inserts_inside_the_selection_and_never_cuts_the_next_subtask(page: Page, server):
    open_video(page, server)
    select_row(page, "Subtask 1.1.2")  # 90-180, pauses near 195, inside 1.1.3
    wait_paused(page)
    page.keyboard.press("+")
    expect(toast(page)).to_have_text("The playhead is in Subtask 1.1.3; select it to insert there")
    for _ in range(3):
        page.keyboard.press("Shift+ArrowLeft")  # back inside the selection, near frame 165
    page.keyboard.press("+")
    expect(toast(page)).to_have_text(re.compile(
        r"^Inserted Subtask 1\.1\.3 · 1\.1\.2 now ends at f\d+ · 'Seal the bag' is now 1\.1\.4 · ⌘Z to undo$"))
    expect(head(page)).to_have_text("Subtask 1.1.3")
    expect(page.locator("#desc")).not_to_be_focused()  # from the keyboard: keys stay on the timeline
    page.keyboard.press("a")  # an unnamed step can't be approved
    expect(page.locator(".editor .msg.err")).to_have_text("Describe it first (E)")
    expect(word(page)).to_have_text("Pending")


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

