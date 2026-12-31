"""A LeRobot task in the browser: the draft a review starts from, the episode lock, Next episode, and leaving a review
without losing work."""
import json
import re
import time

import pytest
from playwright.sync_api import Page, expect

from robocheck import tasks

from .test_packed_episode import EPISODES, open_episode, packed  # noqa: F401 (packed is a fixture)

pytestmark = pytest.mark.e2e
CAMERA = "observation.images.top"


@pytest.fixture
def task(packed):  # noqa: F811
    """The packed file's two episodes as one imported task, each with the dataset's labels and Claude's draft."""
    ids = {}
    for i, name in enumerate(EPISODES):
        video_id = ids[i] = f"owner__packed__{name}"
        record = packed.root / "episodes" / f"{video_id}.json"
        record.write_text(json.dumps(json.loads(record.read_text()) | {"camera": CAMERA}))
        seed = packed.root / "predictions" / f"{video_id}.seed-test.json"
        pred = json.loads(seed.read_text())
        seed.unlink()
        for model in ("dataset", "claude"):
            pred["model"] = model
            pred["segments"][1]["text"] = f"Grasp, by {model}"
            (packed.root / "predictions" / f"{video_id}.{model}.json").write_text(json.dumps(pred))
    tasks.add(packed.root, "owner/packed", "Fold the towel", CAMERA, ids, labels_by="machine")
    return packed


def saved(server, episode: int) -> dict:
    return json.loads((server.root / "reviews" / f"owner__packed__ep{episode}.json").read_text())


def test_the_draft_can_be_changed_until_the_first_save(page: Page, task):
    open_episode(page, task, "ep 0")
    line = page.locator(".draft-source")
    expect(line).to_contain_text("Draft: Claude")
    expect(page.locator("#desc")).to_have_value("Grasp, by claude")
    page.keyboard.press("a")
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")
    line.get_by_role("button", name="Change").click()
    page.get_by_role("menuitem", name="Dataset labels, written by a machine").click()
    page.get_by_role("dialog").get_by_role("button", name="Discard").click()  # as when leaving
    expect(line).to_contain_text("Draft: Dataset labels, written by a machine")
    expect(page.locator("#desc")).to_have_value("Grasp, by dataset")
    page.keyboard.press("a")
    page.keyboard.press("Control+s")
    expect(line).to_contain_text("Started from: Dataset labels")
    expect(line.get_by_role("button", name="Change")).to_have_count(0)
    assert saved(task, 0)["prediction_set"]["file"].endswith(".dataset.json")


def test_the_datasets_episode_cannot_be_moved_renamed_or_deleted(page: Page, task):
    open_episode(page, task, "ep 0")
    expect(page.locator(".counts")).not_to_contain_text("Cycles")
    expect(page.locator(".chips")).not_to_contain_text("Cycles")
    page.locator(".row[data-id=e001]").click()
    editor = page.locator("aside.editor")
    expect(editor.locator("#desc")).to_be_disabled()
    expect(editor.get_by_role("button", name=re.compile("to playhead")).first).to_be_disabled()
    expect(editor.get_by_role("button", name="Delete the episode and its subtasks")).to_have_attribute("aria-disabled", "true")
    page.keyboard.press("Control+Backspace")  # the key meets the same rule on the server
    expect(editor.get_by_role("alert")).to_be_visible()
    expect(page.locator(".unsaved")).to_have_count(0)


def test_next_episode_saves_what_was_typed_and_moves_on(page: Page, task):
    open_episode(page, task, "ep 0")
    page.keyboard.press("e")
    page.locator("#desc").fill("Grab the towel")
    page.get_by_role("button", name="Next episode").click()
    expect(page.locator(".picker")).to_contain_text("ep 1")
    assert "Grab the towel" in [s["text"] for s in saved(task, 0)["segments"]]


def test_next_episode_stays_when_the_save_fails(page: Page, task):
    open_episode(page, task, "ep 0")
    page.route("**/api/videos/*", lambda r: r.fulfill(status=500, json={"detail": "disk full"})
               if r.request.method == "PUT" else r.continue_())
    page.keyboard.press("a")
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")
    page.keyboard.press("Shift+J")
    expect(page.locator(".save-status")).to_contain_text("Save failed")
    expect(page.locator(".picker")).to_contain_text("ep 0")
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")


def test_next_episode_is_off_when_every_other_episode_is_reviewed(page: Page, task):
    open_episode(page, task, "ep 1")
    for key in "aja":  # both subtasks; the last one decided approves the episode
        page.keyboard.press(key)
        page.wait_for_timeout(150)
    expect(page.locator(".unsaved")).to_have_text("2 unsaved changes")
    page.get_by_role("button", name="Next episode").click()
    expect(page.locator(".picker")).to_contain_text("ep 0")
    expect(page.get_by_role("button", name="Next episode")).to_be_disabled()


def test_leaving_waits_for_an_edit_on_its_way_and_asks(page: Page, task):
    """Regression (2026-12-25): the answer of an edit still on its way landed in the next episode, and what was typed
    in the name box was lost without a question."""
    open_episode(page, task, "ep 0")

    def slow(route):
        time.sleep(0.5)
        route.continue_()
    page.route("**/apply", slow)
    page.keyboard.press("e")
    page.locator("#desc").fill("Grab the towel")
    page.locator(".picker").click()
    page.locator(".video-item", has_text="ep 1").click()
    page.get_by_role("dialog", name="Save your changes first?").get_by_role("button", name="Save").click()
    expect(page.locator(".picker")).to_contain_text("ep 1")
    expect(page.locator(".unsaved")).to_have_count(0)
    assert "Grab the towel" in [s["text"] for s in saved(task, 0)["segments"]]


def test_sign_out_asks_before_unsaved_work_is_lost(page: Page, task):
    """Regression (2026-12-25): Sign out dropped unsaved changes without a word."""
    open_episode(page, task, "ep 0")
    page.keyboard.press("a")
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("dialog").get_by_role("button", name="Cancel").click()
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("dialog").get_by_role("button", name="Discard").click()
    expect(page.get_by_label("Password")).to_be_visible()


def test_undoing_an_added_step_selects_a_step_that_exists(page: Page, task):
    """Regression (2026-12-25): the undone step stayed selected, so the editor went empty and keys did nothing."""
    open_episode(page, task, "ep 0")
    for _ in range(2):  # a new step starts inside the first one
        page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("+")
    page.keyboard.press("[")
    page.keyboard.press("Enter")
    expect(page.locator(".unsaved")).to_have_text("1 unsaved change")
    page.locator(".ehead").click()  # out of the name box
    page.keyboard.press("Control+z")
    expect(page.locator(".unsaved")).to_have_count(0)
    expect(page.locator(".ehead")).to_contain_text("Subtask 1.")


def test_an_add_refused_while_the_server_is_down_can_be_tried_again(page: Page, task):
    """Regression (2026-12-25): the panel stayed on "Adding…" for good."""
    open_episode(page, task, "ep 0")
    page.route("**/apply", lambda r: r.abort())
    for _ in range(2):
        page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("+")
    page.keyboard.press("[")
    page.keyboard.press("Enter")
    expect(page.get_by_role("alert").filter(has_text="Couldn't apply your last change")).to_be_visible()
    page.keyboard.press("Enter")  # refused by the stopped queue
    page.wait_for_timeout(300)
    expect(page.locator(".inserting .btn.primary", has_text="Add subtask")).to_be_visible()


def test_the_picker_opens_on_the_dataset_being_reviewed(page: Page, task):
    """QA 2026-12-31: it opened on every dataset, so the one being reviewed had to be chosen again each time."""
    record = json.loads((task.root / "episodes" / "owner__packed__ep1.json").read_text())
    (task.root / "episodes" / "owner__other__ep7.json").write_text(json.dumps(record | {"dataset": "owner/other", "episode_index": 7}))
    open_episode(page, task, "ep 0")
    picker, button = page.get_by_role("dialog", name="Pick an episode"), page.locator("#picker")
    button.click()
    expect(picker.get_by_label("Dataset")).to_have_value("packed")
    expect(picker.locator(".group-name")).to_have_text(["packed · Fold the towel"])
    picker.get_by_label("Dataset").select_option("all")  # the others are one choice away
    expect(picker.locator(".group-name")).to_have_count(2)
    page.keyboard.press("Escape")
    button.click()
    expect(picker.get_by_label("Dataset")).to_have_value("packed")
    picker.get_by_label("Dataset").select_option("other")
    picker.locator(".video-item").click()
    expect(button).to_contain_text("other")
    button.click()
    expect(picker.get_by_label("Dataset")).to_have_value("other")  # it follows the open episode
