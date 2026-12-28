"""Record the README's captioned demo and its screenshots: python scripts/readme_media.py [OUT_DIR]

Drives the built review app over a temporary copy of the data folder's labels and reviews (videos are linked, not
copied), so nothing saved here changes. Needs episode 4404 of HIW-500 "restocking fridge" imported, playwright and ffmpeg.
Writes demo.gif, review.png and overview.png to OUT_DIR (docs/media), and demo.mp4 to exports/, outside git.
"""
import base64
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
from robocheck.accounts import Accounts  # noqa: E402
from robocheck.server import create_app  # noqa: E402

VIDEO = "BitRobot__HIW-500-LeRobot__ep004404__head"
W, H, BAR = 1280, 720, 64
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


def play(page, shots: Path) -> None:
    app = page.frame_locator("iframe")

    def say(text: str, key: str = "", hold: float = 0) -> None:
        page.evaluate("([t, k]) => { document.getElementById('text').textContent = t; document.getElementById('key').textContent = k }",
                      [text, key])
        page.wait_for_timeout(hold * 1000)

    def press(key: str, shown: str, text: str, hold: float) -> None:
        say(text, shown)
        page.keyboard.press(key)
        page.wait_for_timeout(hold * 1000)

    def step(name: str) -> None:
        app.locator(".outline, aside, nav").get_by_text(name, exact=True).first.click()

    def playhead(seconds: float) -> None:
        track = app.locator(".track").nth(2).bounding_box()
        page.mouse.click(track["x"] + track["width"] * seconds / 94.37, track["y"] + track["height"] / 2)

    step("pick cup")
    page.keyboard.press("Space")  # selecting plays the step; hold it still for the first caption
    say("robocheck: check the labels on each step of a robot video", hold=2.8)
    press("Space", "Space", "plays the step", 3.4)
    for _ in range(3):
        press("j", "J", "goes to the next step", 0.8)
    playhead(53)
    if app.locator(".btn.play").inner_text().startswith("Play"):
        page.keyboard.press("Space")
    say('This label says "food", but the robot is holding a cup', hold=4.4)
    page.keyboard.press("Space")
    page.wait_for_timeout(600)
    press("e", "E", "edits the name", 0.9)
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("place cup to fridge", delay=55)
    page.wait_for_timeout(500)
    press("Enter", "Enter", "saves the new name", 1.4)
    playhead(46.5)
    say("The step really starts a little earlier", hold=0.8)
    for _ in range(7):  # to 44.2 s, as in the finished review
        page.keyboard.press("Shift+ArrowLeft")
        page.wait_for_timeout(120)
    press("[", "[", "starts it here", 1.6)
    playhead(71.7)
    say("and it ends once the cup is in", hold=1.4)
    press("]", "]", "ends it here", 1.6)
    press("a", "A", "approves the fixed step", 1.6)
    page.screenshot(path=shots / "review.png")
    press("ControlOrMeta+s", "⌘S", "saves your review. The dataset itself is never changed", 2.2)
    app.locator("#overview-link").click()
    app.get_by_role("button", name="Update model").wait_for()
    app.get_by_role("button", name="Update model").hover()
    say("Update model trains a model on your fixes, to draft more episodes", hold=3.2)
    for _ in range(19):
        page.mouse.wheel(0, 20)
        page.wait_for_timeout(30)
    say("The Overview sums up what was wrong in the labels", hold=3.8)
    page.screenshot(path=shots / "overview.png")


def record(url: str, shots: Path, frames: Path) -> list[tuple[Path, float]]:
    """Play the demo, saving every frame the browser paints with its time."""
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
        if not app.locator(".video-item").count():  # with no episode open the list is open already
            app.locator(".picker").click()
        app.locator(".video-item", has_text="4404").click()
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
        play(page, shots)
        cast.send("Page.stopScreencast")
        browser.close()
    return got


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "media"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root, frames = Path(tmp) / "data", Path(tmp) / "frames"
        root.mkdir()
        frames.mkdir()
        data_copy(root)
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
        got = record(f"http://127.0.0.1:{port}", Path(tmp), frames)
        server.should_exit = True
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
        subprocess.run([*source, "-vf", "fps=8,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=160:stats_mode=diff[p];"
                        "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle", str(out / "demo.gif")], check=True)
        print(f"{len(got)} frames, {got[-1][1] - got[0][1]:.0f} s; demo.gif {(out / 'demo.gif').stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
