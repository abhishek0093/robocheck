"""Review server: serves the web app, the videos and the review API on 127.0.0.1 only (eng review D4).

The server keeps no per-reviewer state. Unsaved edits live in the page (design review D4); the page
sends its working document with each edit, and Python applies the rules (eng D2). Save writes the
next revision of reviews/<video_id>.json, refusing if someone saved since the page opened it (eng D3).
"""
import json
import subprocess
import threading
from collections import Counter
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import add_data, handoff, label, learn, library, lerobot, llm, overview, reviews, tasks, write_data
from .accounts import SESSION_SECONDS, Accounts
from .models import EpisodeRecord, ReviewFile, live

COOKIE = "robocheck_session"


class Login(BaseModel):
    username: str
    password: str


class ApplyRequest(BaseModel):
    doc: ReviewFile
    edit: dict


class SaveRequest(BaseModel):
    doc: ReviewFile
    base_revision: int
    overwrite: bool = False


def episode_label(video_id: str, record) -> dict:
    """How the picker names an episode: its dataset's short name, its task and "ep 12" (design D3)."""
    if record is None or record.episode_index is None:
        return {"dataset": "local", "task": record.task if record else None, "episode": video_id}
    return {"dataset": (record.dataset or "local").rsplit("/", 1)[-1], "task": record.task,
            "episode": f"ep {record.episode_index}"}


class RunRequest(BaseModel):
    key: str


class UseRequest(BaseModel):
    number: int


class LookRequest(BaseModel):
    source: str
    camera: str | None = None
    task: str | None = None
    count: int | None = None
    find: str = ""


class AddRequest(LookRequest):
    how: Literal["check", "scratch"]
    name: str = ""
    labels_by: tasks.LabelsBy | None = None


class KeyRequest(BaseModel):
    api_key: str


class GuideRequest(BaseModel):
    text: str


class LabelRequest(BaseModel):
    episodes: list[int]  # those the page named beside the button, so nothing else is sent


class Unavailable(Exception):
    """A video that can't be reviewed right now; the stage shows the message and the fix (design D5, eng D8)."""


def create_app(root: Path = library.ROOT, accounts: Accounts | None = None, web_dir: Path | None = None,
               demo: int | None = None) -> FastAPI:
    """demo: the number of label mistakes in the demo's own temporary folder (demo.py), the one case with no sign-in."""
    reviews_dir = root / "reviews"
    web_dir = web_dir or root / "web" / "dist"
    accounts = accounts or Accounts(root / "app.db")
    app = FastAPI(title="robocheck", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.accounts = accounts
    # Only this machine's own names: a web page elsewhere can point its domain at 127.0.0.1, but not change this header.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    # Save handlers run in a thread pool: the revision check and the write must happen as one step.
    save_lock = threading.Lock()

    def current_user(request: Request) -> str:
        user = "you" if demo else accounts.user_for(request.cookies.get(COOKIE))
        if user is None:
            raise HTTPException(401, "Sign in again")
        return user

    def known(video_id: str) -> None:
        """Only ids with an episode record resolve to files, so no path can escape the data folders."""
        if video_id not in library.video_ids(root):
            raise HTTPException(404, f"Unknown video {video_id}")

    def episode(video_id: str) -> EpisodeRecord:
        try:
            record = library.read_record(root, video_id)
        except ValueError as err:
            raise Unavailable(f"{err}, then Reload") from err
        source = root / record.file
        if not source.exists() or source.stat().st_size == 0:
            raise Unavailable(f"{record.file} is missing or empty (0 bytes); download it again, then Reload")
        return record

    def timing(video_id: str) -> dict:
        record = episode(video_id)
        return {"num_frames": record.num_frames, "fps": record.fps}

    def reviews_path(video_id: str) -> Path:
        return reviews_dir / f"{video_id}.json"

    def read_saved(video_id: str) -> ReviewFile | None:
        path = reviews_path(video_id)
        if not path.exists():
            return None
        try:
            return reviews.load(path)
        except reviews.LoadError as err:  # eng D8: never fall back to predictions
            raise Unavailable(f"reviews/{video_id}.json can't be read: {err}. Fix or move the file, then Reload")

    def saved_for(video_id: str, info: dict) -> ReviewFile | None:
        """The saved review, refused if it was saved for other timing than the video's metadata gives now."""
        saved = read_saved(video_id)
        mismatch = reviews.timing_mismatch(saved, info) if saved is not None else None
        if mismatch:
            raise Unavailable(f"{mismatch}. Run make frames to check the episode, fix whichever file is wrong, then Reload")
        return saved

    def drafts(video_id: str, record: EpisodeRecord | None, known_tasks: dict | None = None,
               listed: list[str] | None = None) -> list[tasks.Draft]:
        """The versions a review of this episode can start from, the default first (tasks.drafts)."""
        try:
            task_key = tasks.record_key(record)
            task = None if task_key is None else known_tasks.get(task_key) if known_tasks is not None \
                else tasks.load(root, task_key)
            return tasks.drafts(root, video_id, task, listed)
        except ValueError as err:
            raise Unavailable(str(err)) from err

    def open_review(video_id: str, draft: str | None = None) -> ReviewFile:
        """The saved review, or revision 0 built from the draft asked for by file name (default: the first)."""
        record, info = episode(video_id), timing(video_id)
        if draft is None:
            saved = saved_for(video_id, info)
            if saved is not None:
                return saved
        found = drafts(video_id, record)
        chosen = found[0] if found and draft is None else next((d for d in found if d.file == draft), None)
        if draft is not None and chosen is None:
            raise Unavailable(f"{draft} is not a draft of this episode; Reload")
        if chosen is None:
            if not reviews.is_locked(record):
                return reviews.empty_review(video_id, info["num_frames"], info["fps"])
            doc = reviews.from_prediction(lerobot.episode_prediction(video_id, record, [], "dataset", ""),
                                          info["num_frames"], info["fps"], "none")
            doc.prediction_set = None  # the episode itself, with no labels to start from
            return doc
        try:
            doc = reviews.from_prediction(tasks.read_draft(chosen, video_id), info["num_frames"], info["fps"], chosen.file)
        except ValueError as err:
            raise Unavailable(str(err)) from err
        if problem := reviews.lock_problem(doc, record):
            raise Unavailable(f"{chosen.file} does not fit the episode: {problem}")
        return doc

    def task_names(video_id: str, record: EpisodeRecord) -> list[list]:
        """Each subtask name used in the other episodes of this episode's dataset and task, with its number of uses,
        most used first, for the name list (eng D24, D25): from an episode's saved review (its live steps) if it has
        one, else from its prediction file. An episode whose files can't be read is skipped here; opening it names
        the problem."""
        uses = Counter()
        known_tasks, listed = tasks.load_all(root), tasks.prediction_names(root)
        for other in library.video_ids(root):
            if other == video_id:
                continue
            try:
                rec = library.read_record(root, other)
                if rec is None or (rec.dataset, rec.task) != (record.dataset, record.task):
                    continue
                saved = read_saved(other)
                if saved is not None:
                    texts = [s.text for s in live(saved.segments) if s.level == "subtask" and not s.idle]
                else:
                    found = drafts(other, rec, known_tasks, listed)
                    pred = tasks.read_draft(found[0], other) if found else None
                    texts = [s.text for s in pred.segments if s.level == "subtask"] if pred else []
            except (ValueError, Unavailable):
                continue
            uses.update(t.strip() for t in texts if t.strip())
        return [[name, n] for name, n in sorted(uses.items(), key=lambda kv: (-kv[1], kv[0]))]

    def skipped_labels(doc: ReviewFile) -> list[dict]:
        """The labels the import could not show (imports/<prediction file>.skipped.json, design DR5), for the
        outline's "left out" rows."""
        if doc.prediction_set is None:
            return []
        path = root / "imports" / f"{doc.prediction_set.file.removesuffix('.json')}.skipped.json"
        if not path.exists():
            return []
        try:
            return json.loads(path.read_text())
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise Unavailable(f"imports/{path.name} can't be read ({err}); run make import-labels again, then Reload")

    def unavailable(err: Unavailable) -> HTTPException:
        return HTTPException(409, {"message": str(err)})

    def checked(video_id: str, doc: ReviewFile) -> ReviewFile:
        if doc.video.video_id != video_id:
            raise HTTPException(422, "This document belongs to another video")
        info = timing(video_id)
        if (doc.video.num_frames, doc.video.fps) != (info["num_frames"], info["fps"]):
            raise HTTPException(422, "Frame count or fps does not match this video; reload the video")
        if problem := reviews.lock_problem(doc, episode(video_id)):
            raise HTTPException(422, problem)
        reviews.refresh(doc)
        return doc

    @app.post("/api/login")
    def login(body: Login, response: Response):
        if not accounts.verify(body.username, body.password):
            raise HTTPException(401, "Username or password is wrong")
        response.set_cookie(COOKIE, accounts.start_session(body.username), max_age=SESSION_SECONDS,
                            httponly=True, samesite="strict")
        return {"username": body.username}

    @app.post("/api/logout", status_code=204)
    def logout(request: Request, response: Response):
        accounts.end_session(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE)

    @app.get("/api/me")
    def me(request: Request):
        """Who is signed in, or null; the page asks this on load, so "nobody" is not an error."""
        return {"username": "you" if demo else accounts.user_for(request.cookies.get(COOKIE)), "demo": demo}

    @app.get("/api/videos")
    def list_videos(user: str = Depends(current_user)):
        out = []
        try:
            known_tasks, listed = tasks.load_all(root), tasks.prediction_names(root)
        except ValueError as err:
            raise HTTPException(500, str(err)) from err
        for video_id in library.video_ids(root):
            try:
                record = library.read_record(root, video_id)
            except ValueError:
                record = None  # episode() below names what's wrong with the file
            # drafted: a model's prediction is (or was, before the first save) where the review started
            item = {"video_id": video_id, **episode_label(video_id, record), "problem": None, "revision": 0,
                    "counts": None, "drafted": False, "status": "not-started", "task_key": tasks.record_key(record)}
            try:
                saved = saved_for(video_id, timing(video_id))
                if saved is not None:
                    item["revision"], item["counts"] = saved.revision, reviews.counts(saved)
                    item["drafted"] = saved.prediction_set is not None
                    item["status"] = reviews.status(saved)
                else:
                    found = drafts(video_id, record, known_tasks, listed)
                    item["drafted"] = bool(found) and found[0].by == "machine"
            except Unavailable as err:
                item["problem"] = str(err)
            out.append(item)
        return out

    @app.get("/api/videos/{video_id}")
    def get_video(video_id: str, draft: str | None = None, user: str = Depends(current_user)):
        """The review; for the player, the episode's first frame in its video file (a packed file holds many); the
        step names used in the task's other episodes (the name list); the labels the import left out; and the drafts
        the review can start from. draft: start from that one (its file name) instead of the default or a saved
        review; nothing changes until the review is saved."""
        known(video_id)
        try:
            doc = open_review(video_id, draft)
            record = episode(video_id)
            skipped = skipped_labels(doc)
            versions = [{"file": d.file, "label": d.label, "by": d.by} for d in drafts(video_id, record)]
        except Unavailable as err:
            raise unavailable(err) from err
        return {"doc": doc.model_dump(), "view": reviews.view(doc), "start_frame": record.start_frame,
                "names": task_names(video_id, record), "skipped": skipped, "drafts": versions,
                "locked": reviews.is_locked(record)}

    @app.get("/api/videos/{video_id}/video")
    def get_video_file(video_id: str, user: str = Depends(current_user)):
        """The original video file, read in place; FileResponse answers byte ranges, which seeking needs."""
        known(video_id)
        try:
            source = root / episode(video_id).file
        except Unavailable as err:
            raise HTTPException(404, str(err)) from err
        return FileResponse(source, media_type="video/mp4")

    @app.post("/api/videos/{video_id}/apply")
    def apply(video_id: str, body: ApplyRequest, user: str = Depends(current_user)):
        known(video_id)
        # apply_edit checks every edit field itself (BlockedEdit names it), so an exception other than these is
        # a bug and surfaces as a 500 with its traceback, never as a fake "Malformed edit" (ENG-4).
        try:
            doc = checked(video_id, body.doc)
            new = reviews.apply_edit(doc, body.edit, user, locked=reviews.is_locked(episode(video_id)))
        except Unavailable as err:
            raise unavailable(err) from err
        except reviews.BlockedEdit as err:
            raise HTTPException(422, str(err))
        # changed: false for a no-op edit, so the page adds no undo step and no toast (ENG-10).
        return {"doc": new.model_dump(), "view": reviews.view(new), "changed": new != doc}

    @app.put("/api/videos/{video_id}")
    def save(video_id: str, body: SaveRequest, user: str = Depends(current_user)):
        known(video_id)
        try:
            doc = checked(video_id, body.doc)
        except Unavailable as err:
            raise unavailable(err) from err
        with save_lock:
            try:
                saved = read_saved(video_id)
            except Unavailable as err:
                raise unavailable(err) from err
            current = saved.revision if saved else 0
            if current != body.base_revision and not body.overwrite:
                raise HTTPException(409, {"conflict": {"revision": current,
                                                       "saved_by": saved.saved_by if saved else None,
                                                       "saved_at": saved.saved_at if saved else None}})
            doc.revision, doc.saved_at, doc.saved_by = current + 1, reviews.now(), user
            reviews.save_atomic(doc, reviews_path(video_id))
        return {"doc": doc.model_dump(), "view": reviews.view(doc)}

    def imported(key: str) -> None:
        """Only keys that have a task file resolve to paths."""
        if key not in {p.stem for p in (root / tasks.TASKS).glob("*.json")}:
            raise HTTPException(404, "Unknown task")

    def run_or_refuse(action) -> dict | None:
        try:
            action()
        except learn.Refused as err:
            raise HTTPException(409, {"message": str(err)}) from err
        return learn.state(root)

    @app.get("/api/run")
    def run_state(user: str = Depends(current_user)):
        """How far the last run is, for the header line and the Overview."""
        return learn.state(root)

    @app.get("/api/tasks/{key}")
    def get_overview(key: str, user: str = Depends(current_user)):
        imported(key)
        try:
            return {**overview.overview(root, key), "run": learn.state(root), "cost": learn.estimate(root, key)}
        except ValueError as err:
            raise HTTPException(409, {"message": str(err)}) from err

    @app.post("/api/run")
    def start_run(body: RunRequest, user: str = Depends(current_user)):
        imported(body.key)
        if demo:
            raise HTTPException(409, {"message": "The demo does not train a model"})
        if blocked := overview.overview(root, body.key)["blocked"]:
            raise HTTPException(409, {"message": blocked})
        return run_or_refuse(lambda: learn.start(root, body.key))

    @app.post("/api/run/stop")
    def stop_run(body: RunRequest, user: str = Depends(current_user)):
        return run_or_refuse(lambda: learn.stop(root))

    @app.post("/api/tasks/{key}/use")
    def use_model(key: str, body: UseRequest, user: str = Depends(current_user)):
        """Put a kept model into use and draft with it. Refused during a run, which may be about to choose one."""
        imported(key)
        state = learn.state(root)
        if state and state["status"] == "running":
            raise HTTPException(409, {"message": "A run is on; wait for it, or stop it first"})

        def switch():
            learn.use(root, key, body.number)
            learn.start(root, key, drafts_only=True)
        return run_or_refuse(switch)

    def not_in_the_demo(what: str = "The demo does not label with Claude") -> None:
        """The demo has no sign-in, so it never touches the computer's saved key or its folders."""
        if demo:
            raise HTTPException(409, {"message": what})

    # These take a JSON body, which a page of another site can't send here, though a sign-in cookie would go with it.
    @app.post("/api/new/look")
    def look_at_data(body: LookRequest, user: str = Depends(current_user)):
        """What is at a folder or a Hugging Face name; adds nothing."""
        not_in_the_demo("The demo does not add data")
        try:
            return add_data.look(root, body.source, body.camera, body.task, body.count, body.find)
        except (ValueError, OSError) as err:
            raise HTTPException(409, {"message": str(err)}) from err

    @app.post("/api/new/add")
    def add_new_data(body: AddRequest, user: str = Depends(current_user)):
        """Add its episodes, in a run of its own; a Hugging Face dataset's files are downloaded."""
        not_in_the_demo("The demo does not add data")
        return run_or_refuse(lambda: add_data.start(root, body.how, body.source, body.name, body.task or "", body.camera,
                                                    body.count, body.labels_by))

    @app.post("/api/write")
    def write_dataset(body: RunRequest, user: str = Depends(current_user)):
        """The dataset's finished reviews in a new folder in its own layout, in a run of its own."""
        not_in_the_demo("The demo does not write datasets")
        imported(body.key)
        return run_or_refuse(lambda: write_data.start(root, body.key))

    @app.put("/api/claude-key", status_code=204)
    def save_claude_key(body: KeyRequest, user: str = Depends(current_user)):
        """Keep an Anthropic API key outside the data folder. No answer of this server ever holds it."""
        not_in_the_demo()
        try:
            llm.save_claude_key(body.api_key)
        except llm.CantAsk as err:
            raise HTTPException(409, {"message": str(err)}) from None

    @app.delete("/api/claude-key", status_code=204)
    def remove_claude_key(user: str = Depends(current_user)):
        not_in_the_demo()
        llm.save_key(llm.Model().address, None)

    def label_page(key: str) -> dict:
        try:
            return label.page(root, tasks.load(root, key))
        except (ValueError, OSError, subprocess.CalledProcessError) as err:
            raise HTTPException(409, {"message": str(err)}) from err

    @app.get("/api/tasks/{key}/label")
    def get_label(key: str, user: str = Depends(current_user)):
        not_in_the_demo()
        imported(key)
        return label_page(key)

    @app.put("/api/tasks/{key}/guide")
    def save_guide(key: str, body: GuideRequest, user: str = Depends(current_user)):
        """Keep the guide as typed, finished or not; the answer says what it still lacks."""
        not_in_the_demo()
        imported(key)
        tasks.write_atomic(label.guide_path(root, key), body.text)
        return label_page(key)

    @app.post("/api/tasks/{key}/label")
    def start_label(key: str, body: LabelRequest, user: str = Depends(current_user)):
        """Send the named episodes' still frames and the guide to Claude: the page's button, pressed beside what it
        sends and costs."""
        not_in_the_demo()
        imported(key)
        known_episodes = {e.episode_index for e in tasks.load(root, key).episodes}
        if not body.episodes or set(body.episodes) - known_episodes:
            raise HTTPException(422, "Name episodes of this task")
        return run_or_refuse(lambda: label.start(root, key, body.episodes))

    @app.post("/api/tasks/{key}/handoff")
    def prepare_handoff(key: str, body: LabelRequest, user: str = Depends(current_user)):
        """Write the folder the user's own Claude Code labels from. Sends nothing."""
        not_in_the_demo()
        imported(key)
        if not body.episodes or set(body.episodes) - {e.episode_index for e in tasks.load(root, key).episodes}:
            raise HTTPException(422, "Name episodes of this task")
        try:
            handoff.prepare(root, key, body.episodes)
        except (learn.Refused, OSError, subprocess.CalledProcessError) as err:
            raise HTTPException(409, {"message": str(err)}) from err
        return label_page(key)

    if (web_dir / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=web_dir / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404, "Not found")
            return FileResponse(web_dir / "index.html")
    else:
        @app.get("/", include_in_schema=False)
        def not_built():
            return HTMLResponse("<p>The web app is not built yet. Run <code>make install</code>.</p>")

    return app
