# Moving an episode into the neighbouring cycle (plan 2026-10-12 B), on the founder's shape: Cycle 2's first episode
# was deleted before deletes took subtasks along, so its two subtasks are live, parentless and flagged.
import re

import pytest
from playwright.sync_api import Page, expect

from roboreview import reviews
from roboreview.models import PredictionFile

from .test_review_app import sign_in
from .test_structure import head, menu, row_of, toast

pytestmark = pytest.mark.e2e

SEGMENTS = [
    {"level": "cycle", "start_frame": 0, "end_frame": 280, "text": "Pack shirts"},
    {"level": "episode", "start_frame": 0, "end_frame": 270, "text": "Pack one shirt"},
    {"level": "subtask", "start_frame": 0, "end_frame": 270, "text": "Pick up a polybag"},
    {"level": "cycle", "start_frame": 300, "end_frame": 600, "text": "Pack shirts"},
    {"level": "episode", "start_frame": 310, "end_frame": 400, "text": "Bag one shirt"},
    {"level": "subtask", "start_frame": 310, "end_frame": 350, "text": "Insert the shirt"},
    {"level": "subtask", "start_frame": 350, "end_frame": 400, "text": "Seal the bag"},
    {"level": "episode", "start_frame": 420, "end_frame": 590, "text": "Carry the stack"},
    {"level": "subtask", "start_frame": 420, "end_frame": 590, "text": "Walk to the table"},
]


@pytest.fixture
def founder_shape(server):
    pred = PredictionFile(video_id="vid_00000", model="seed-test", version="1", segments=SEGMENTS)
    doc = reviews.from_prediction(pred, 600, 30.0, "vid_00000.seed-test.json")
    episode = next(s for s in doc.segments if s.level == "episode" and s.start_frame == 310)
    episode.review.status, episode.review.deleted = "rejected", True
    reviews.refresh(doc)
    reviews.save_atomic(doc, server.reviews)
    return server


def test_the_first_episode_of_a_cycle_moves_into_the_cycle_before_and_a_restores_it(page: Page, founder_shape):
    sign_in(page, founder_shape)
    page.locator(".video-item", has_text="00000").click()
    expect(page.locator(".row.flagged")).to_have_count(2)  # its subtasks have no episode
    gone = row_of(page, "Bag one shirt, Deleted")
    expect(gone).to_be_visible()
    # Hide deleted keeps it: it still holds live subtasks, so nothing can be hidden and no toggle shows.
    expect(page.get_by_role("button", name=re.compile("deleted"))).to_have_count(0)
    # The episode after it is not the first of its cycle, so it has nothing to offer.
    page.locator(".row:not(.closeout)[aria-label^='Episode 2.1,']").click(button="right")
    expect(menu(page)).to_have_count(0)
    gone.click(button="right")
    expect(menu(page).get_by_role("menuitem")).to_have_text(["Move into Cycle 1"])
    menu(page).get_by_role("menuitem", name="Move into Cycle 1").click()
    expect(toast(page)).to_have_text(
        "Moved the deleted episode into Cycle 1 · Cycle 2 now starts at f400 · A restores it · ⌘Z to undo")
    page.keyboard.press("a")
    expect(toast(page)).to_have_text("Restored Episode 1.2 as approved · ⌘Z to undo")
    expect(page.locator(".row.flagged")).to_have_count(0)
    expect(page.locator(".row[aria-label^='Subtask 1.2.1, Insert the shirt']")).to_be_visible()
    page.keyboard.press("Enter")  # into its subtasks to check them
    expect(head(page)).to_have_text("Subtask 1.2.1")
    # Undo takes both steps back and returns to the moved episode, not to the cycle.
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+z")
    expect(toast(page)).to_contain_text("Undid: Moved the deleted episode into Cycle 1")
    expect(head(page)).to_have_text("Episode")
    expect(page.locator(".row.flagged")).to_have_count(2)
