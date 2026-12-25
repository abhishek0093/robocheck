"""Reviewing a dataset's own labels in the browser (eng E8): the label mistake line and its Change list (design DR10),
the step-name list (eng D24/D25, design D28-D33) and the labels the import left out (design DR5). On the packed
two-episode 20 fps clip."""
import json
import re

import pytest
from playwright.sync_api import Page, expect

from .test_packed_episode import open_episode, packed  # noqa: F401 (packed is a fixture)
from .test_review_app import select_row

pytestmark = pytest.mark.e2e
NAMES = ".name-list [role='option']"


def step_text(page: Page, label: str):
    return page.locator(f".row[aria-label^='Subtask {label},'] .rtext")


def unsaved(page: Page):
    return page.get_by_text(re.compile("unsaved change"))


def other_episode_names(root, names):
    """Give episode 1 its own step names, so episode 0's list has an "Other episodes of this task" group."""
    path = root / "predictions" / "owner__packed__ep1.seed-test.json"
    pred = json.loads(path.read_text())
    for seg, name in zip([s for s in pred["segments"] if s["level"] == "subtask"], names):
        seg["text"] = name
    path.write_text(json.dumps(pred))


def test_the_vlm_mistake_is_set_with_t_saved_and_kept_after_a_reload(page: Page, packed):  # noqa: F811
    open_episode(page, packed, "ep 0")
    line = page.locator(".editor .mistake")
    expect(line).to_contain_text("Label mistake: Not decided yet")
    page.keyboard.press("a")
    expect(line).to_contain_text("Label mistake: None")
    page.keyboard.press("t")
    menu = page.get_by_role("menu", name=re.compile("Label mistake of"))
    expect(menu.get_by_role("menuitem").first).to_have_text("From your edits · None")
    menu.get_by_role("menuitem", name="Out of order").click()
    expect(line).to_contain_text("Label mistake: Out of order (set by you)")
    expect(page.locator(".toast")).to_contain_text("Label mistake on 1.1: Out of order · ⌘Z to undo")
    page.keyboard.press("Control+s")
    expect(page.locator(".save-status")).to_have_text("Saved")
    saved = json.loads((packed.root / "reviews" / "owner__packed__ep0.json").read_text())
    assert [s["review"]["error_type"] for s in saved["segments"] if s["level"] == "subtask"] == ["out_of_order", None]
    page.reload()
    page.locator(".video-item", has_text="ep 0").click()
    select_row(page, "Subtask 1.1")  # the open selects the first pending step, 1.2
    expect(page.locator(".editor .mistake")).to_contain_text("Label mistake: Out of order (set by you)")
    page.keyboard.press("t")
    page.get_by_role("menuitem", name="From your edits · None").click()  # back to what the edits say
    expect(page.locator(".editor .mistake")).to_contain_text("Label mistake: None")
    expect(page.locator(".editor .mistake")).not_to_contain_text("set by you")


def test_e_opens_the_name_list_and_a_pick_saves_one_undoable_edit(page: Page, packed):  # noqa: F811
    other_episode_names(packed.root, ["Smooth the towel.", "Fold the towel."])
    open_episode(page, packed, "ep 0")
    box = page.locator("#desc")
    page.keyboard.press("e")
    expect(page.locator(".name-list .name-group")).to_have_text(["This episode", "Other episodes of this task"])
    expect(page.locator(NAMES)).to_have_text([re.compile(r"^Fold the towel\.\s*2$"), re.compile(r"^Grasp the towel\.\s*1$"),
                                              re.compile(r"^Smooth the towel\.\s*1$")])  # unfiltered, most used first
    expect(box).to_have_attribute("aria-expanded", "true")
    box.fill("Grasp the towel. now")
    expect(page.locator(".name-notice")).to_have_text('New name "Grasp the towel. now" · ⏎')
    box.fill("smo")
    expect(page.locator(NAMES)).to_have_count(1)
    expect(page.locator(".name-option.active")).to_have_count(0)  # no highlight until ↓ (D29)
    box.press("ArrowDown")
    expect(page.locator(".name-option.active")).to_contain_text("Smooth the towel.")
    box.press("Enter")
    expect(step_text(page, "1.1")).to_have_text("Smooth the towel.")
    expect(page.get_by_text("1 unsaved change")).to_be_visible()  # one edit, not "smo" first
    expect(page.locator(".editor .mistake")).to_contain_text("Wrong name (from your edit), not decided yet")
    expect(page.locator(".name-list")).to_have_count(0)
    page.keyboard.press("Control+z")
    expect(step_text(page, "1.1")).to_have_text("Grasp the towel.")
    expect(unsaved(page)).to_have_count(0)


def test_a_click_picks_without_saving_the_typed_text_first(page: Page, packed):  # noqa: F811
    other_episode_names(packed.root, ["Smooth the towel.", "Fold the towel."])
    open_episode(page, packed, "ep 0")
    box = page.locator("#desc")
    box.click()
    box.fill("Smo")
    page.locator(NAMES, has_text="Smooth the towel.").click()
    expect(step_text(page, "1.1")).to_have_text("Smooth the towel.")
    expect(page.get_by_text("1 unsaved change")).to_be_visible()
    page.keyboard.press("Control+z")
    expect(step_text(page, "1.1")).to_have_text("Grasp the towel.")  # never "Smo"


def test_typing_then_enter_keeps_the_typed_text_and_esc_closes_before_it_reverts(page: Page, packed):  # noqa: F811
    open_episode(page, packed, "ep 0")
    box = page.locator("#desc")
    page.keyboard.press("e")
    box.fill("Grasp")
    expect(page.locator(NAMES)).to_have_count(1)
    box.press("Enter")  # no highlight: Enter saves what was typed, not the matching name (D29)
    expect(step_text(page, "1.1")).to_have_text("Grasp")
    page.keyboard.press("e")
    box.fill("Fold")
    box.press("Escape")  # the first Esc closes the list and keeps the text (D31)
    expect(page.locator(".name-list")).to_have_count(0)
    expect(box).to_have_value("Fold")
    expect(box).to_be_focused()
    box.press("Escape")  # the second reverts and leaves the box
    expect(box).to_have_value("Grasp")
    expect(box).not_to_be_focused()


def test_picking_the_current_name_changes_nothing(page: Page, packed):  # noqa: F811
    open_episode(page, packed, "ep 0")
    page.keyboard.press("e")
    page.locator(NAMES, has_text="Grasp the towel.").click()
    expect(page.locator(".name-list")).to_have_count(0)
    page.wait_for_timeout(300)
    expect(unsaved(page)).to_have_count(0)


def test_in_the_new_subtask_panel_a_pick_fills_the_field_and_enter_adds(page: Page, packed):  # noqa: F811
    open_episode(page, packed, "ep 0")
    select_row(page, "Subtask 1.2")
    page.locator(".editor").get_by_role("button", name="Add a step below").click()
    panel = page.locator(".ipanel")
    expect(panel).to_be_focused()  # the panel takes focus on the next frame; E then moves it to the name field
    page.keyboard.press("e")
    field = panel.locator(".ip-desc")
    expect(field).to_be_focused()
    expect(page.locator(NAMES)).to_have_count(2)
    field.press("ArrowDown")
    field.press("Enter")
    expect(field).to_have_value("Fold the towel.")
    expect(panel).to_be_visible()  # the pick only filled the field (D30)


def test_a_new_name_is_offered_on_another_episode_of_the_task(page: Page, packed):  # noqa: F811
    open_episode(page, packed, "ep 0")
    box = page.locator("#desc")
    page.keyboard.press("e")
    box.fill("Spread the towel flat")
    box.press("Enter")
    page.keyboard.press("Control+s")
    expect(page.locator(".save-status")).to_have_text("Saved")
    page.locator(".picker").click()
    page.locator(".video-item", has_text="ep 1").click()
    expect(page.locator(".fbar .fr")).to_contain_text("/ 180")  # episode 1 has loaded
    page.keyboard.press("e")
    expect(page.locator(".name-list [role='group']", has_text="Other episodes of this task").locator("[role='option']")) \
        .to_have_text([re.compile(r"^Spread the towel flat\s*1$")])
    page.locator(NAMES, has_text="Spread the towel flat").click()  # pick, save, reload: the picked name stays
    page.keyboard.press("Control+s")
    expect(page.locator(".save-status")).to_have_text("Saved")
    page.reload()
    page.locator(".video-item", has_text="ep 1").click()
    expect(step_text(page, "1.1")).to_have_text("Spread the towel flat")


def test_labels_the_import_left_out_are_listed_where_they_were_and_can_be_hidden(page: Page, packed):  # noqa: F811
    (packed.root / "imports").mkdir()
    (packed.root / "imports" / "owner__packed__ep0.seed-test.skipped.json").write_text(json.dumps([
        {"text": "Grasp the corner", "start_s": 3.0, "end_s": 3.01, "reason": "shorter than a frame", "kept": False},
        {"text": "Release", "start_s": 9.0, "end_s": 9.5, "reason": "outside episode", "kept": False}]))
    open_episode(page, packed, "ep 0")
    rows = page.locator(".row.left-out")
    expect(rows).to_have_text([re.compile("left out\\s*f60 · Grasp the corner · too short \\(0.01 s\\)"),
                               re.compile("left out\\s*f180 · Release · outside episode")])
    labels = page.locator(".tree [role='treeitem']").evaluate_all("rows => rows.map(r => r.getAttribute('aria-label'))")
    assert labels.index("f60 · Grasp the corner · too short (0.01 s), Left out by import") == 3  # after Subtask 1.2
    rows.first.click()
    expect(page.locator(".fbar .fr b")).to_have_text("60")
    page.get_by_role("button", name="Hide left out (2)").click()
    expect(rows).to_have_count(0)
    page.reload()
    page.locator(".video-item", has_text="ep 0").click()
    expect(page.get_by_role("button", name="Show left out (2)")).to_be_visible()  # remembered per browser
    expect(page.locator(".row.left-out")).to_have_count(0)


def test_focus_the_app_moves_to_the_name_box_opens_no_list_until_arrow_down(page: Page, packed):  # noqa: F811
    open_episode(page, packed, "ep 0")
    page.locator(".editor").get_by_role("button", name="Merge with next").click()  # a mouse merge: name it next (H1)
    box = page.locator("#desc")
    expect(box).to_be_focused()
    expect(page.locator(".name-list")).to_have_count(0)  # only E or a click opens it (D28)
    box.press("ArrowDown")
    expect(page.locator(NAMES)).to_have_count(3)  # the merged step's joined name, and the two from episode 1
