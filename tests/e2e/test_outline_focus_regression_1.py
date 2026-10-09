# Regression: ISSUE-001 — keyboard focus stayed on the old outline row after ArrowDown moved the selection
# Found by /qa on 2026-10-09
# Report: .gstack/qa-reports/qa-report-127-0-0-1-2026-10-09.md
import pytest
from playwright.sync_api import Page, expect

from .test_review_app import open_video

pytestmark = pytest.mark.e2e


def test_arrow_keys_in_the_outline_move_focus_with_the_selection(page: Page, server):
    open_video(page, server)
    selected = page.locator("[role=treeitem][aria-selected=true]")
    selected.focus()
    page.keyboard.press("ArrowDown")
    expect(selected).to_have_attribute("aria-label", "Subtask 1.1.2, Insert the shirt, Pending")
    focused = page.evaluate("document.activeElement.getAttribute('aria-label')")
    assert focused == "Subtask 1.1.2, Insert the shirt, Pending"
    page.keyboard.press("ArrowUp")
    assert page.evaluate("document.activeElement.getAttribute('aria-label')").startswith("Subtask 1.1.1,")
