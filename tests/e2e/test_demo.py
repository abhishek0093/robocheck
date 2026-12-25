"""The demo in the browser: no sign-in, a mistake found and fixed, its count on the Overview, and no model update."""
import pytest
from playwright.sync_api import Page, expect

from robocheck import demo
from robocheck.server import create_app

from .conftest import REPO, LiveServer

pytestmark = pytest.mark.e2e


@pytest.fixture
def url(tmp_path):
    demo.make_clips(tmp_path / "clips")
    demo.fill(tmp_path / "data", tmp_path / "clips")
    live = LiveServer(create_app(tmp_path / "data", web_dir=REPO / "web" / "dist", demo=demo.MISTAKES), demo.free_port(None))
    live.start()
    yield live.url
    live.stop()


def test_a_visitor_fixes_a_wrong_name_and_sees_it_counted(page: Page, url):
    page.goto(url)
    page.locator(".video-item").first.click()  # no sign-in on the way
    expect(page.locator(".draft-source")).to_be_visible()
    expect(page.locator(".demo-note")).to_have_text("Demo: 4 label mistakes to find")
    expect(page.get_by_role("button", name="Sign out")).to_have_count(0)
    page.keyboard.press("e")
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("pick red block")
    page.keyboard.press("Enter")
    for left in range(4):
        page.keyboard.press("a")
        expect(page.locator(".counts")).to_contain_text(f"Subtasks {left + 1}/4")
        page.keyboard.press("n")
    page.keyboard.press("ControlOrMeta+s")
    expect(page.locator(".save-status.saved")).to_be_visible()
    page.locator("#overview-link").click()
    expect(page.get_by_role("row", name="Wrong name")).to_contain_text("1")
    expect(page.get_by_text("This demo does not train a model.")).to_be_visible()
    expect(page.get_by_role("button", name="Update model")).to_have_count(0)
