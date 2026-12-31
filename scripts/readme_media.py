"""Record the README's captioned demo and its screenshots: python scripts/readme_media.py [OUT_DIR]

First, from raw videos to drafts: three HIW-500 recordings as plain .mp4 files in a new data folder, with the answers Claude
Code gave for them (ANSWERS); its minutes of work are cut. Then, checking labels a dataset has: the built review app over a
temporary copy of the data folder's labels and reviews (videos are linked, not copied), so nothing saved here changes. Needs
episodes 4404, 6624, 8918 and 8992 of HIW-500 "restocking fridge" imported, playwright and ffmpeg.
Writes demo.gif, review.png and overview.png to OUT_DIR (docs/media), and demo.mp4 to exports/, outside git.
"""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from robocheck import handoff, library, tasks  # noqa: E402
from robocheck.accounts import Accounts  # noqa: E402
from robocheck.server import create_app  # noqa: E402
from robocheck.video import seek_args  # noqa: E402

VIDEO = "BitRobot__HIW-500-LeRobot__ep004404__head"
W, H, BAR = 1280, 720, 64
STEPS = ("move to table", "pick up item", "move to fridge", "open fridge", "place item in fridge", "close fridge")
# Claude Code's answers for the raw videos, from their sheets of stills and GUIDE: when each of STEPS starts, in seconds.
ANSWERS = {6624: (0, 21.5, 28.5, 39.5, 51.5, 66), 8918: (0, 9.5, 14, 19.5, 32, 49.5), 8992: (0, 7, 11.5, 17, 36, 46.5)}
GUIDE = """# Labelling guide: Restock the fridge

## What the videos show
A robot in a home puts food and drinks into a fridge, seen from its head camera.

## Steps

### move to table
Starts when the robot sets off for the table. Ends when it stops there.

### pick up item
Starts when a hand reaches for the item. Ends when it has left the table.

### move to fridge
Starts when the robot turns away from the table. Ends when it stops at the fridge.

### open fridge
Starts when a hand reaches for the door. Ends when the door stands open.

### place item in fridge
Starts when the item moves into the fridge. Ends when the hand is out again.

### close fridge
Starts when a hand reaches for the open door. Ends when the door is shut.

## Special cases
List a step again each time the robot does it again.

## How exact
Within half a second.
"""
COPIED = ("episodes", "imports", "predictions", "reviews", "tasks", "names", "models")
# The app in a frame, over a bar that says what is happening and which key was pressed (colours and font: DESIGN.md).
PAGE = f"""<!doctype html><link rel="stylesheet" href="CSS"><style>
body {{ margin: 0; background: #111213; overflow: hidden }} iframe {{ border: 0; display: block; width: {W}px; height: {H}px }}
#bar {{ height: {BAR}px; display: flex; align-items: center; gap: 16px; padding: 0 24px; color: #ECEDEE;
       font: 600 24px "IBM Plex Sans", sans-serif }}
#key {{ font: 600 20px "IBM Plex Mono", monospace; background: #F6F8F6; color: #17201B; border-radius: 4px; padding: 4px 12px }}
#key:empty {{ display: none }}</style><iframe src="/"></iframe><div id="bar"><span id="key"></span><span id="text"></span></div>"""


def data_copy(root: Path) -> None:
    for name in COPIED:
        shutil.copytree(ROOT / name, root / name)
    (root / "downloads").symlink_to(ROOT / "downloads")
    (root / "reviews" / f"{VIDEO}.json").unlink()  # so the episode opens on the dataset's own labels
    for draft in [*(root / "predictions").glob(f"{VIDEO}.*"), *(root / "models").glob(f"*/*/drafts/{VIDEO}.json")]:
        if draft.name != f"{VIDEO}.dataset.json":
            draft.unlink()


def raw_videos(folder: Path) -> None:
    folder.mkdir(parents=True)
    ids = {r.episode_index: r for v in library.video_ids(ROOT) if (r := library.read_record(ROOT, v)) and "HIW-500" in (r.dataset or "")}
    for n in ANSWERS:
        subprocess.run(["ffmpeg", "-v", "error", *seek_args(ids[n].start_frame, ids[n].fps), "-i", str(ROOT / ids[n].file),
                        "-frames:v", str(ids[n].num_frames), "-vf", "setpts=PTS-STARTPTS,scale=1280:-2", "-r", str(ids[n].fps),
                        "-c:v", "libx264", "-crf", "21", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-an",
                        str(folder / f"recording-{n}.mp4")], check=True)


def say(page, text: str, key: str = "", hold: float = 0) -> None:
    page.evaluate("([t, k]) => { document.getElementById('text').textContent = t; document.getElementById('key').textContent = k }",
                  [text, key])
    page.wait_for_timeout(hold * 1000)


def from_raw(page, root: Path, cuts: list[tuple[float, float]]) -> None:
    """New task to drafts, in the empty data folder root. cuts: gets the waits to leave out of the film, in clock time."""
    app = page.frame_locator("iframe")

    def wait(locator) -> None:
        page.wait_for_timeout(700)
        since = time.time()
        locator.wait_for()
        cuts.append((since, time.time()))
    app.get_by_role("button", name="+ New task").click()
    say(page, "robocheck: start from a folder of robot videos", hold=1.6)
    app.get_by_role("radio", name="Label from scratch").check()
    page.wait_for_timeout(500)
    app.get_by_label("Folder on this computer").press_sequentially("~/hiw-500-videos", delay=45)
    page.keyboard.press("Enter")
    app.get_by_label("What the robot does").press_sequentially("Restock the fridge", delay=45)
    page.wait_for_timeout(900)
    app.get_by_role("button", name="Add 3 episodes").click()
    guide = app.get_by_label("Labelling guide")
    wait(guide)
    guide.fill(GUIDE)
    guide.evaluate("e => { e.rows = 14; e.scrollTop = 0; e.scrollIntoView({ block: 'center' }) }")
    say(page, "Write what the steps are, and when each starts", hold=1.2)
    for _ in range(20):
        guide.evaluate("e => e.scrollBy(0, 12)")
        page.wait_for_timeout(40)
    page.wait_for_timeout(1400)
    app.get_by_role("radio", name="With Claude Code").check()
    app.get_by_role("button", name="Prepare 3 episodes").click()
    wait(app.locator(".ov-paste"))
    app.locator(".ov-paste").evaluate("e => e.scrollIntoView({ block: 'center' })")
    say(page, "Your own Claude Code drafts the steps. An API key works too", hold=3.2)
    folder = handoff.folders(root, next(iter(tasks.load_all(root))))[-1]
    for i, starts in enumerate(ANSWERS.values()):
        (folder / "answers" / f"ep{i}.json").write_text(json.dumps({"steps": [{"name": n, "start": s} for n, s in zip(STEPS, starts)]}))
    handoff.take(root, folder)
    last = app.get_by_text("Last run: 3 drafted")
    wait(last)
    last.evaluate("e => e.scrollIntoView({ block: 'center' })")
    say(page, "A few minutes later (waits are cut): the drafts are in", hold=2.4)
    app.get_by_role("button", name="Review next episode").click()
    app.locator(".draft-source").get_by_text("AI draft 1").wait_for()
    app.locator(".outline, aside, nav").get_by_text("pick up item", exact=True).first.click()
    say(page, "Check every step Claude drafted against the video", hold=3.4)
    for _ in range(2):
        say(page, "goes to the next step", "J")
        page.keyboard.press("j")
        page.wait_for_timeout(1500)


def play(page, shots: Path) -> None:
    app = page.frame_locator("iframe")

    def press(key: str, shown: str, text: str, hold: float) -> None:
        say(page, text, shown)
        page.keyboard.press(key)
        page.wait_for_timeout(hold * 1000)

    def step(name: str) -> None:
        app.locator(".outline, aside, nav").get_by_text(name, exact=True).first.click()

    def playhead(seconds: float) -> None:
        track = app.locator(".track").nth(2).bounding_box()
        page.mouse.click(track["x"] + track["width"] * seconds / 94.37, track["y"] + track["height"] / 2)

    step("pick cup")
    page.keyboard.press("Space")  # selecting plays the step; hold it still for the first caption
    say(page, "Your dataset has labels already? Check them the same way", hold=2.8)
    press("Space", "Space", "plays the step", 3.4)
    for _ in range(3):
        press("j", "J", "goes to the next step", 0.8)
    playhead(53)
    if app.locator(".btn.play").inner_text().startswith("Play"):
        page.keyboard.press("Space")
    say(page, 'This label says "food", but the robot is holding a cup', hold=4.4)
    page.keyboard.press("Space")
    page.wait_for_timeout(600)
    press("e", "E", "edits the name", 0.9)
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("place cup to fridge", delay=55)
    page.wait_for_timeout(500)
    press("Enter", "Enter", "saves the new name", 1.4)
    playhead(46.5)
    say(page, "The step really starts a little earlier", hold=0.8)
    for _ in range(7):  # to 44.2 s, as in the finished review
        page.keyboard.press("Shift+ArrowLeft")
        page.wait_for_timeout(120)
    press("[", "[", "starts it here", 1.6)
    playhead(71.7)
    say(page, "and it ends once the cup is in", hold=1.4)
    press("]", "]", "ends it here", 1.6)
    press("a", "A", "approves the fixed step", 1.6)
    page.screenshot(path=shots / "review.png")
    press("ControlOrMeta+s", "⌘S", "saves your review. The dataset itself is never changed", 2.2)
    app.locator("#overview-link").click()
    update = app.get_by_role("button", name="Update model")
    update.wait_for()
    wrong = app.get_by_role("heading", name="What was wrong in the dataset's labels")
    wrong.evaluate("e => { e.style.scrollMarginTop = '72px'; e.scrollIntoView({ block: 'start', behavior: 'smooth' }) }")
    say(page, "The Overview sums up what was wrong in the labels", hold=3.2)
    page.screenshot(path=shots / "overview.png")
    app.get_by_role("heading", level=1).evaluate("e => e.scrollIntoView({ block: 'center', behavior: 'smooth' })")
    page.wait_for_timeout(700)
    update.hover()
    say(page, "Train a model on your fixes, to draft more episodes", hold=3)
    app.get_by_role("button", name="Write labelled dataset").hover()
    say(page, "Then write a new LeRobot dataset with your labels", hold=3)


def record(url: str, frames: Path, scene, episode: str | None) -> list[tuple[Path, float]]:
    """Play a scene, saving every frame the browser paints with its time. episode: opened before it starts."""
    got = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": W, "height": H + BAR})
        page.set_default_timeout(8000)
        page.goto(url)
        page.locator("input").nth(0).fill("reviewer")
        page.locator("input").nth(1).fill("demo")
        page.get_by_role("button", name="Sign in").click()
        page.locator(".picker").wait_for()
        css = page.locator("link[rel=stylesheet]").get_attribute("href")
        page.route("**/readme-demo", lambda r: r.fulfill(content_type="text/html", body=PAGE.replace("CSS", css)))
        page.goto(f"{url}/readme-demo")
        app = page.frame_locator("iframe")
        app.locator(".picker").wait_for()
        page.wait_for_timeout(1000)
        if not app.locator(".popover").count():  # with no episode open the list is open already
            app.locator(".picker").click()
        if episode:
            app.locator(".video-item", has_text=episode).click()
            app.locator(".stage-msg").wait_for(state="detached")
            # HIW-500 does not say who wrote its labels, and the app's default wording is "a machine": leave that wording out.
            app.locator("body").evaluate('''b => b.insertAdjacentHTML("beforeend",
                "<style>.draft-source, .overview table.narrow + p.meta { display: none }</style>")''')
        page.wait_for_timeout(1000)
        cast = page.context.new_cdp_session(page)

        def keep(e) -> None:
            path = frames / f"{len(got):05d}.png"
            path.write_bytes(base64.b64decode(e["data"]))
            got.append((path, e["metadata"]["timestamp"]))
            cast.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

        cast.on("Page.screencastFrame", keep)
        cast.send("Page.startScreencast", {"format": "png"})
        scene(page)
        cast.send("Page.stopScreencast")
        browser.close()
    return got


def scene(root: Path, frames: Path, play_it, episode: str | None = None) -> list[tuple[Path, float]]:
    """Record a scene of the app over the data folder root."""
    frames.mkdir()
    accounts = Accounts(root / "app.db")
    accounts.add_user("reviewer", "demo")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(root, accounts, web_dir=ROOT / "web" / "dist"),
                                           host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    got = record(f"http://127.0.0.1:{port}", frames, play_it, episode)
    server.should_exit = True
    return got


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "media"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="robocheck-", dir="/tmp") as tmp:  # a short path: the first scene shows it
        root, raw, home = Path(tmp) / "data", Path(tmp) / "raw", Path(tmp) / "home"
        root.mkdir()
        raw.mkdir()
        data_copy(root)
        raw_videos(home / "hiw-500-videos")
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / "Library/Caches/ms-playwright"))
        os.environ.setdefault("TORCH_HOME", str(Path.home() / ".cache/torch"))  # the encoder, so the button says Update model
        os.environ["HOME"] = str(home)  # so ~ is that folder, and no saved API key is found
        cuts = []
        first = scene(raw, Path(tmp) / "first", lambda page: from_raw(page, raw, cuts))
        first = [(f, t - sum(max(min(t, b) - a, 0) for a, b in cuts)) for f, t in first]
        second = scene(root, Path(tmp) / "second", lambda page: play(page, Path(tmp)), "4404")
        got = first + [(f, t - second[0][1] + first[-1][1] + 0.5) for f, t in second]
        # Cropped here: a cropped screenshot would change the size of the frames being recorded.
        for name in ("review.png", "overview.png"):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(Path(tmp) / name), "-vf", f"crop={W}:{H}:0:0", str(out / name)],
                           check=True)
        ends = [t for _, t in got[1:]] + [got[-1][1] + 1.5]
        listing = Path(tmp) / "frames.txt"
        listing.write_text("".join(f"file '{f}'\nduration {max(end - t, 0.001):.4f}\n" for (f, t), end in zip(got, ends)))
        source = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing)]
        (ROOT / "exports").mkdir(exist_ok=True)
        subprocess.run([*source, "-vf", "fps=30", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        str(ROOT / "exports" / "demo.mp4")], check=True)
        subprocess.run([*source, "-vf", "fps=6,scale=880:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=200:stats_mode=full[p];"
                        "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle", str(out / "demo.gif")], check=True)
        print(f"{len(got)} frames, {got[-1][1] - got[0][1]:.0f} s; demo.gif {(out / 'demo.gif').stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
