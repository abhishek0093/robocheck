"""New task, from raw videos to a labelled dataset, in the browser. The background runs are the real ones; Claude is a
stand-in that speaks Anthropic's API (claude_server.py), or a script that does what Claude Code is asked to."""
import json
import re
import subprocess

import pytest
from claude_server import KEY, ClaudeServer, use
from playwright.sync_api import Page, expect
from test_from_videos import clip as make_clip

from robocheck import add_data, from_videos, handoff, learn, lerobot, tasks

from .test_review_app import sign_in

pytestmark = pytest.mark.e2e
GUIDE = "# Guide\n\n## What the videos show\nAn arm.\n\n## Steps\n\n### pick\nAt the start.\n\n### place\nAt the cup.\n"
GOOD = {"steps": [{"name": "pick", "start": 0}, {"name": "place", "start": 0.5}]}


@pytest.fixture
def videos(tmp_path_factory):
    folder = tmp_path_factory.mktemp("mine") / "cup videos"
    for i in range(5):
        make_clip(folder / f"{i}.mp4", 40, "20", "320x240")
    return folder


@pytest.fixture
def claude(tmp_path_factory, monkeypatch):
    server = ClaudeServer([GOOD])
    use(server, tmp_path_factory.mktemp("home"), monkeypatch)
    yield server
    server.close()


def new_task(page: Page, how: str, source):
    page.set_default_timeout(8_000)
    page.get_by_role("button", name="+ New task").click()
    expect(page.get_by_role("heading", level=1)).to_be_focused()
    page.get_by_role("radio", name=how).check()
    page.get_by_label("Folder on this computer").fill(str(source))
    page.get_by_label("Folder on this computer").press("Enter")


def add_videos(page: Page, server, videos):
    sign_in(page, server)
    new_task(page, "Label from scratch", videos)
    expect(page.get_by_text("5 videos, 320x240.")).to_be_visible()
    page.get_by_label("What the robot does").fill("Stack the cups")
    page.get_by_role("button", name="Add 5 episodes").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("cup-videos · Stack the cups", timeout=15_000)
    guide = page.get_by_label("Labelling guide")
    guide.fill(GUIDE)
    return tasks.key("local/cup-videos", "Stack the cups", from_videos.CAMERA)


def test_from_raw_videos_to_a_labelled_dataset_with_an_api_key(page: Page, server, videos, claude):
    key = add_videos(page, server, videos)
    page.get_by_label("Anthropic API key").fill(KEY)
    page.get_by_role("button", name="Save key").click()
    start = page.get_by_role("button", name="Try it on 4 episodes")
    expect(start).to_be_enabled()
    expect(start).to_have_class(re.compile("primary"))
    expect(page.locator(".btn.primary")).to_have_count(1 + page.locator(".app .btn.primary").count())
    start.click()
    expect(page.get_by_text("Last run: 4 drafted")).to_be_visible(timeout=20_000)
    assert claude.problems == [] and len(claude.requests) == 4
    page.get_by_role("button", name="Review next episode").click()
    expect(page.locator(".picker")).to_contain_text("ep 0")  # the first one, open since it was added, now with its draft
    expect(page.locator(".draft-source")).to_contain_text("Draft: AI draft 1")
    for done in ("1", "2"):
        page.keyboard.press("a")
        expect(page.locator(".counts .num").first).to_have_text(done)
        page.keyboard.press("j")
    page.keyboard.press("ControlOrMeta+s")
    expect(page.locator(".save-status.saved")).to_be_visible()
    page.get_by_role("button", name="Overview").click()
    page.get_by_role("button", name="Write labelled dataset").click()
    expect(page.get_by_text("Written to exports/local__cup-videos-labelled")).to_be_visible(timeout=15_000)
    expect(page.get_by_text("1 episode has your labels")).to_be_visible()
    written = server.root / "exports/local__cup-videos-labelled/data/chunk-000/file-000.parquet"
    assert [t for t, _ in lerobot.subtask_starts(written)[0]] == ["pick", "place"]
    assert [e.episode_index for e in tasks.load(server.root, key).episodes] == [0, 1, 2, 3, 4]


def test_the_users_own_claude_code_writes_the_drafts(page: Page, server, videos, claude):
    key = add_videos(page, server, videos)
    page.get_by_role("radio", name="With Claude Code").check()
    expect(page.get_by_label("Anthropic API key")).to_have_count(0)
    page.get_by_role("button", name="Prepare 4 episodes").click()
    expect(page.locator(".ov-paste pre")).to_contain_text('claude "Read INSTRUCTIONS.md', timeout=15_000)
    expect(page.get_by_text("0 of 4 answered so far.")).to_be_visible()
    (folder,) = handoff.folders(server.root, key)
    for e in (0, 1, 2, 4):
        (folder / "answers" / f"ep{e}.json").write_text(json.dumps(GOOD))
    expect(page.get_by_text("4 of 4 answered so far.")).to_be_visible(timeout=8_000)
    command = re.search(r"```\n\s*(cd .*)\n", (folder / "INSTRUCTIONS.md").read_text())[1]
    subprocess.run(command, shell=True, check=True, capture_output=True)
    expect(page.get_by_text("Last run: 4 drafted.")).to_be_visible(timeout=8_000)
    expect(page.locator(".ov-paste")).to_have_count(0)
    assert claude.requests == []  # robocheck itself asked nobody
    page.get_by_role("button", name="Review next episode").click()
    expect(page.locator(".draft-source")).to_contain_text("Draft: AI draft 1")


def test_a_long_first_video_waits_behind_the_overview_and_drafts_still_appear(page: Page, server, tmp_path_factory, claude):
    folder = tmp_path_factory.mktemp("mine") / "cup videos"
    for i in range(5):
        make_clip(folder / f"{i}.mp4", 500, "20", "320x240")  # 25 s: it would play all through the wait below
    key = add_videos(page, server, folder)
    paused = "v => v.paused"
    expect(page.locator(".app video")).to_have_js_property("readyState", 4)
    assert page.locator(".app video").evaluate(paused)  # behind the Overview nothing plays
    page.get_by_role("radio", name="With Claude Code").check()
    page.get_by_role("button", name="Prepare 4 episodes").click()
    expect(page.locator(".ov-paste")).to_be_visible(timeout=15_000)
    (work,) = handoff.folders(server.root, key)
    for e in (0, 1, 2, 4):
        (work / "answers" / f"ep{e}.json").write_text(json.dumps(GOOD))
    handoff.take(server.root, work)
    expect(page.get_by_text("Last run: 4 drafted.")).to_be_visible(timeout=8_000)
    page.get_by_role("button", name="Review next episode").click()
    expect(page.locator(".draft-source")).to_contain_text("Draft: AI draft 1")
    expect(page.locator(".app video")).to_have_js_property("paused", False)  # now it is on screen


def test_labels_a_dataset_has_are_opened_to_check(page: Page, server, videos, tmp_path_factory):
    plain, labelled = tmp_path_factory.mktemp("sets") / "plain", tmp_path_factory.mktemp("sets") / "labelled"
    from_videos.make_dataset(videos, "Stack", plain)
    side = plain.with_name("l.parquet")
    lerobot.write_sidecar([{"episode_index": 0, "start_frame": 0, "end_frame": 40, "text": "stack", "source": "x", "error_type": []}], side, {})
    lerobot.apply_labels(plain, side, labelled)
    sign_in(page, server)
    new_task(page, "Check labels I already have", plain)
    expect(page.get_by_text("This dataset has no step labels to check.")).to_be_visible()
    page.get_by_role("button", name="Label it from scratch instead").click()
    expect(page.get_by_role("button", name="Add 5 episodes")).to_be_enabled()
    page.get_by_label("Folder on this computer").fill(str(labelled))
    expect(page.get_by_role("button", name="Add 5 episodes")).to_have_count(0)  # what was found belongs to the other folder
    page.get_by_role("button", name="Check", exact=True).click()
    page.get_by_role("button", name="Check them instead").click()
    page.get_by_label("Who wrote the labels").select_option("People")
    page.get_by_role("button", name="Add 5 episodes").click()
    expect(page.locator(".draft-source")).to_contain_text("Dataset labels, written by people", timeout=15_000)
    expect(page.locator(".overview")).to_have_count(0)


def test_a_wrong_folder_and_a_bad_video_are_said_beside_the_box_and_typing_is_kept(page: Page, server, videos):
    sign_in(page, server)
    new_task(page, "Label from scratch", "/no/such/folder")
    expect(page.get_by_role("alert")).to_have_text("There is no folder at /no/such/folder")
    page.keyboard.press("Escape")
    expect(page.locator(".overview")).to_have_count(0)
    expect(page.locator("#picker")).to_be_focused()
    page.locator("#picker").click()
    page.get_by_role("button", name="+ New task").click()
    expect(page.get_by_label("Folder on this computer")).to_have_value("/no/such/folder")
    make_clip(videos / "small.mp4", 20, "20", "80x60")
    page.get_by_label("Folder on this computer").fill(str(videos))
    page.get_by_role("button", name="Check", exact=True).click()
    page.get_by_label("What the robot does").fill("Stack")
    page.get_by_role("button", name="Add 6 episodes").click()
    expect(page.get_by_role("alert")).to_contain_text("small.mp4: 80x60 at 20 fps", timeout=15_000)
    assert not (server.root / "downloads/local/cup-videos").exists()


def test_a_download_shows_its_size_first_then_how_far_it_is_and_the_header_leads_back(page: Page, server, monkeypatch):
    seen = {"kind": "dataset", "hub": True, "source": "o/cups", "name": "o/cups", "labelled": False, "cameras": ["top", "side"], "camera": "top",
            "episodes": 88, "tasks": [("Stack", 85), ("Fold", 3)], "task_count": 2, "task": "Stack", "left": 85, "imported": 0, "count": 20, "need_mb": 522, "free_mb": 204_000}
    monkeypatch.setattr(add_data, "look", lambda root, source, camera=None, task=None, count=None, find="": {
        **seen, "camera": camera or "top", "count": count or 20, "need_mb": 26 * (count or 20) + 2})
    runs = []

    def spawn(root, key, module, log, extra, **about):
        runs.append((learn.take_lock(root), json.loads(extra[0])))
        learn.write_state(root, status="running", key=key, stage="Downloading", detail="60 of 132 MB", pid=None, log="log", **about)
    monkeypatch.setattr(learn, "spawn", spawn)
    sign_in(page, server)
    new_task(page, "Label from scratch", "o/cups")
    expect(page.get_by_text("522 MB to download from Hugging Face; 204 GB free here.")).to_be_visible()
    page.get_by_label("Camera").select_option("side")
    page.get_by_label("Episodes").fill("5")
    page.get_by_label("Episodes").press("Tab")
    page.get_by_role("button", name="Download 132 MB and add 5 episodes").click()
    expect(page.get_by_text("Downloading: 60 of 132 MB.")).to_be_visible()
    expect(page.get_by_role("button", name="Stop")).to_be_visible()
    assert {k: runs[0][1][k] for k in ("hub", "camera", "count", "how")} == {"hub": True, "camera": "side", "count": 5, "how": "scratch"}
    page.keyboard.press("Escape")
    line = page.locator(".runline")
    expect(line).to_have_text("Adding data · downloading · 60 of 132 MB")  # with no episode open
    learn.write_state(server.root, status="failed", kind="add", key="k", stage="", detail="", pid=None, log="log", error="No answer from Hugging Face")
    runs[0][0].close()
    expect(line).to_have_text("Adding data failed", timeout=8_000)
    line.click()
    expect(page.get_by_role("alert")).to_contain_text("No answer from Hugging Face")


def test_enter_in_the_episode_count_downloads_nothing_and_shows_the_new_size(page: Page, server, monkeypatch):
    monkeypatch.setattr(add_data, "look", lambda root, source, camera=None, task=None, count=None, find="": {
        "kind": "dataset", "hub": True, "source": source, "name": source, "labelled": False, "cameras": ["top"], "camera": "top", "episodes": 85,
        "tasks": [("Stack", 85)], "task_count": 1, "task": "Stack", "left": 85, "imported": 0, "count": count or 20, "need_mb": 500 * (count or 20), "free_mb": 204_000})
    started = []
    monkeypatch.setattr(add_data, "start", lambda *a, **k: started.append(a))
    sign_in(page, server)
    new_task(page, "Label from scratch", "o/big")
    page.get_by_label("Episodes").fill("2")
    page.get_by_label("Episodes").press("Enter")
    expect(page.get_by_role("button", name="Download 1000 MB and add 2 episodes")).to_be_enabled()
    assert started == []


def test_adding_more_keeps_who_wrote_the_labels(page: Page, server, videos, tmp_path_factory):
    plain, labelled = tmp_path_factory.mktemp("sets") / "plain", tmp_path_factory.mktemp("sets") / "labelled"
    from_videos.make_dataset(videos, "Stack", plain)
    side = plain.with_name("l.parquet")
    lerobot.write_sidecar([{"episode_index": 0, "start_frame": 0, "end_frame": 40, "text": "stack", "source": "x", "error_type": []}], side, {})
    lerobot.apply_labels(plain, side, labelled)
    add_data.add_dataset(server.root, labelled, from_videos.CAMERA, "Stack", 2, labels_by="people")
    key = tasks.key("local/labelled", "Stack", from_videos.CAMERA)
    sign_in(page, server)
    new_task(page, "Check labels I already have", labelled)
    expect(page.get_by_label("Who wrote the labels")).to_have_value("people")
    page.get_by_role("radio", name="Label from scratch").check()
    page.get_by_role("button", name="Add 3 episodes").click()
    expect(page.get_by_role("heading", level=1)).to_contain_text("labelled", timeout=15_000)
    task = tasks.load(server.root, key)
    assert (len(task.episodes), task.labels_by) == (5, "people")


def test_a_dataset_is_picked_from_a_collection_and_a_task_is_searched_among_many(page: Page, server, monkeypatch):
    asked = []

    def look(root, source, camera=None, task=None, count=None, find=""):
        asked.append((source, find))
        if source == "o/many":
            return {"kind": "collection", "source": source, "datasets": ["o/many/ann/cups", "o/many/bob/hats"]}
        if find == "zebra":
            raise add_data.Problem('No task has "zebra" in its name')
        tasks = [("Put the mug down", 7)] if find else [("Stack", 85), ("Fold", 3)]
        return {"kind": "dataset", "hub": True, "source": source, "name": "many/ann__cups", "labelled": False, "cameras": ["top"], "camera": "top",
                "episodes": 9000, "tasks": tasks, "task_count": 4000, "task": tasks[0][0], "left": tasks[0][1], "imported": 0, "count": 5,
                "need_mb": 30, "free_mb": 204_000}
    monkeypatch.setattr(add_data, "look", look)
    sign_in(page, server)
    new_task(page, "Label from scratch", "o/many")
    expect(page.get_by_text("o/many is a collection of 2 datasets. Choose one.")).to_be_visible()
    page.get_by_label("Dataset", exact=True).fill("o/many/ann/cups")
    page.get_by_role("button", name="Open").click()
    expect(page.get_by_label("Folder on this computer")).to_have_value("o/many/ann/cups")
    expect(page.get_by_text("4,000 tasks; the list has the ones with most episodes.")).to_be_visible()
    page.get_by_label("Find a task").fill("zebra")
    page.get_by_label("Find a task").press("Enter")
    expect(page.get_by_role("alert")).to_have_text('No task has "zebra" in its name')
    page.get_by_label("Find a task").fill("mug")
    page.get_by_label("Find a task").press("Enter")
    expect(page.get_by_label("Task", exact=True)).to_have_value("Put the mug down")
    expect(page.get_by_role("button", name="Download 30 MB and add 5 episodes")).to_be_enabled()
    assert asked[-1] == ("o/many/ann/cups", "mug")
