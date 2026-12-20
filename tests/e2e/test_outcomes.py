# Failed attempts (founder, 2026-12-19/20): a subtask the model rated failed shows a red strip on its block, a
# "Failed" tag in the outline and its outcome in the editor; F (or the Failed button) flips it, and the model's
# verdict stays in view next to the fix.
import json
import re

import pytest
from playwright.sync_api import Page, expect

from .conftest import PREDICTION, VIDEO
from .test_review_app import open_video, select_row
from .test_structure import toast

pytestmark = pytest.mark.e2e


def row(page: Page, name: str):
    return page.locator(f".row[aria-label^='{name},']")


def test_a_failed_attempt_shows_in_the_outline_lanes_and_editor_and_f_flips_it(page: Page, server):
    pred = json.loads(json.dumps(PREDICTION))
    pred["segments"][3]["outcome"] = "failed"  # Subtask 1.1.2, as the model rated it
    pred["segments"][2]["outcome"] = "success"  # Subtask 1.1.1
    (server.root / "predictions" / f"{VIDEO}.seed-test.json").write_text(json.dumps(pred))
    open_video(page, server)
    failed_button = page.get_by_role("button", name="Failed attempt")
    expect(page.locator(".editor .frames")).to_contain_text("Success")  # Subtask 1.1.1 is selected on open
    expect(failed_button).to_have_attribute("aria-pressed", "false")
    expect(row(page, "Subtask 1.1.2")).to_have_attribute("aria-label", re.compile(r", failed attempt$"))
    expect(row(page, "Subtask 1.1.2").locator(".failed-tag")).to_have_text("Failed")
    expect(page.locator(".failed-tag")).to_have_count(1)
    expect(page.locator(".blk.failed")).to_have_count(1)
    expect(page.locator(".zblk.failed .zfail")).to_have_text("Failed")

    select_row(page, "Subtask 1.1.2")
    expect(page.locator(".editor .frames .failed-tag")).to_have_text("Failed attempt")
    expect(failed_button).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("f")
    expect(toast(page)).to_have_text("Marked Subtask 1.1.2 a success · ⌘Z to undo")
    expect(failed_button).to_have_attribute("aria-pressed", "false")
    expect(page.locator(".failed-tag")).to_have_count(0)
    expect(page.locator(".blk.failed")).to_have_count(0)
    expect(page.locator(".editor .orig", has_text="Original outcome")).to_have_text("Original outcome: Failed attempt")
    expect(row(page, "Subtask 1.1.2")).to_have_attribute("aria-label", re.compile(r", edited$"))

    # An unrated step: the button marks it failed.
    select_row(page, "Subtask 1.2.1")
    expect(page.locator(".editor .frames")).to_contain_text("Not rated")
    failed_button.click()
    expect(row(page, "Subtask 1.2.1").locator(".failed-tag")).to_have_text("Failed")

    # Only subtasks are attempts: F on an episode says why and changes nothing.
    page.locator(".row:not(.closeout)[aria-label^='Episode 1.1,']").click()
    page.keyboard.press("f")
    expect(page.locator(".editor .msg.err")).to_have_text("Only subtasks are attempts that succeed or fail")
    expect(page.locator(".failed-tag")).to_have_count(1)
