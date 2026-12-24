"""Review server: serves the web app, the videos and the review API on 127.0.0.1 only (eng review D4).

The server keeps no per-reviewer state. Unsaved edits live in the page (design review D4); the page
sends its working document with each edit, and Python applies the rules (eng D2). Save writes the
next revision of reviews/<video_id>.json, refusing if someone saved since the page opened it (eng D3).
"""
import json
import threading
from collections import Counter
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import library, reviews, video
from .accounts import SESSION_SECONDS, Accounts
from .models import EpisodeRecord, PredictionFile, ReviewFile, live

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


class Unavailable(Exception):
    """A video that can't be reviewed right now; the stage shows the message and the fix (design D5, eng D8)."""


def create_app(root: Path = library.ROOT, accounts: Accounts | None = None, web_dir: Path | None = None) -> FastAPI:
    predictions_dir, reviews_dir = root / "predictions", root / "reviews"
    web_dir = web_dir or root / "web" / "dist"
    accounts = accounts or Accounts(root / "app.db")
    app = FastAPI(title="robocheck", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.accounts = accounts
    # Save handlers run in a thread pool: the revision check and the write must happen as one step.
    save_lock = threading.Lock()

    def current_user(request: Request) -> str:
        user = accounts.user_for(request.cookies.get(COOKIE))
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

    def prediction_path(video_id: str) -> Path | None:
        try:
            return library.prediction_for(video_id, predictions_dir)
        except ValueError as err:
            raise Unavailable(str(err))

    def open_review(video_id: str) -> ReviewFile:
        info = timing(video_id)
        saved = saved_for(video_id, info)
        if saved is not None:
            return saved
        pred_path = prediction_path(video_id)
        if pred_path is None:
            return reviews.empty_review(video_id, info["num_frames"], info["fps"])
        try:
            pred = reviews.read_model(pred_path, PredictionFile)
        except reviews.LoadError as err:
            raise Unavailable(f"predictions/{pred_path.name} can't be read: {err}")
        return reviews.from_prediction(pred, info["num_frames"], info["fps"], pred_path.name)

    def task_names(video_id: str, record: EpisodeRecord) -> list[list]:
        """Each subtask name used in the other episodes of this episode's dataset and task, with its number of uses,
        most used first, for the name list (eng D24, D25): from an episode's saved review (its live steps) if it has
        one, else from its prediction file. An episode whose files can't be read is skipped here; opening it names
        the problem."""
        uses = Counter()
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
                    path = prediction_path(other)
                    pred = reviews.read_model(path, PredictionFile) if path else None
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
        return {"username": accounts.user_for(request.cookies.get(COOKIE))}

    @app.get("/api/videos")
    def list_videos(user: str = Depends(current_user)):
        out = []
        for video_id in library.video_ids(root):
            try:
                record = library.read_record(root, video_id)
            except ValueError:
                record = None  # episode() below names what's wrong with the file
            # drafted: a model's prediction is (or was, before the first save) where the review started
            item = {"video_id": video_id, **episode_label(video_id, record), "problem": None, "revision": 0,
                    "counts": None, "drafted": False}
            try:
                saved = saved_for(video_id, timing(video_id))
                if saved is not None:
                    item["revision"], item["counts"] = saved.revision, reviews.counts(saved)
                    item["drafted"] = saved.prediction_set is not None
                else:
                    item["drafted"] = prediction_path(video_id) is not None
            except Unavailable as err:
                item["problem"] = str(err)
            out.append(item)
        return out

    @app.get("/api/videos/{video_id}")
    def get_video(video_id: str, user: str = Depends(current_user)):
        """The review; for the player, the episode's first frame in its video file (a packed file holds many); the
        step names used in the task's other episodes (the name list); and the labels the import left out."""
        known(video_id)
        try:
            doc = open_review(video_id)
            record = episode(video_id)
            skipped = skipped_labels(doc)
        except Unavailable as err:
            raise unavailable(err) from err
        return {"doc": doc.model_dump(), "view": reviews.view(doc), "start_frame": record.start_frame,
                "names": task_names(video_id, record), "skipped": skipped}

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
            new = reviews.apply_edit(doc, body.edit, user)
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
