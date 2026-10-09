"""Review server: serves the web app, the proxies and the review API on 127.0.0.1 only (eng review D4).

The server keeps no per-reviewer state. Unsaved edits live in the page (design review D4); the page
sends its working document with each edit, and Python applies the rules (eng D2). Save writes the
next revision of reviews/<video_id>.json, refusing if someone saved since the page opened it (eng D3).
"""
import json
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from . import library, reviews, video
from .accounts import SESSION_SECONDS, Accounts
from .models import PredictionFile, ReviewFile

COOKIE = "egoreview_session"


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


class Unavailable(Exception):
    """A video that can't be reviewed right now; the stage shows the message and the fix (design D5, eng D8)."""


def create_app(root: Path = library.ROOT, accounts: Accounts | None = None) -> FastAPI:
    videos_dir, proxies_dir = root / "egocentric_sample", root / "proxies"
    predictions_dir, reviews_dir, web_dir = root / "predictions", root / "reviews", root / "web" / "dist"
    accounts = accounts or Accounts(root / "app.db")
    app = FastAPI(title="egoreview", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.accounts = accounts

    def current_user(request: Request) -> str:
        user = accounts.user_for(request.cookies.get(COOKIE))
        if user is None:
            raise HTTPException(401, "Sign in again")
        return user

    def known(video_id: str) -> Path:
        """Only ids listed in the sample metadata resolve to files, so no path can escape the data folders."""
        if video_id not in {p.stem for p in videos_dir.glob("*.json")}:
            raise HTTPException(404, f"Unknown video {video_id}")
        return videos_dir / f"{video_id}.json"

    def timing(video_id: str) -> dict:
        proxy = proxies_dir / f"{video_id}.mp4"
        source = videos_dir / f"{video_id}.mp4"
        if source.exists() and source.stat().st_size == 0 and not proxy.exists():
            raise Unavailable(f"{source.name} is empty (0 bytes); re-download it, then run make proxies")
        sidecar = video.read_sidecar(proxy) if proxy.exists() else None
        if sidecar is None:
            raise Unavailable("No playable proxy for this video yet. Run make proxies, then Reload")
        return sidecar

    def reviews_path(video_id: str) -> Path:
        return reviews_dir / f"{video_id}.json"

    def read_saved(video_id: str) -> ReviewFile | None:
        path = reviews_path(video_id)
        if not path.exists():
            return None
        try:
            return reviews.load(path)
        except (ValueError, ValidationError) as err:  # eng D8: never fall back to predictions
            reason = str(err).splitlines()[0]
            raise Unavailable(f"reviews/{video_id}.json can't be read: {reason}. Fix or move the file, then Reload")

    def open_review(video_id: str) -> ReviewFile:
        info = timing(video_id)
        saved = read_saved(video_id)
        if saved is not None:
            return saved
        try:
            pred_path = library.prediction_for(video_id, predictions_dir)
        except ValueError as err:
            raise Unavailable(str(err))
        if pred_path is None:
            return reviews.empty_review(video_id, info["num_frames"], info["fps"])
        try:
            pred = PredictionFile.model_validate(json.loads(pred_path.read_text()))
        except (ValueError, ValidationError) as err:
            raise Unavailable(f"predictions/{pred_path.name} can't be read: {str(err).splitlines()[0]}")
        return reviews.from_prediction(pred, info["num_frames"], info["fps"], pred_path.name)

    def unavailable(err: Unavailable) -> HTTPException:
        return HTTPException(409, {"message": str(err)})

    def checked(video_id: str, doc: ReviewFile) -> ReviewFile:
        if doc.video.video_id != video_id:
            raise HTTPException(422, "This document belongs to another video")
        info = timing(video_id)
        if doc.video.num_frames != info["num_frames"]:
            raise HTTPException(422, "Frame count does not match this video's proxy; reload the video")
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
        for meta_path in sorted(videos_dir.glob("*.json")):
            meta, video_id = json.loads(meta_path.read_text()), meta_path.stem
            item = {"video_id": video_id, "factory_id": meta.get("factory_id"), "worker_id": meta.get("worker_id"),
                    "clip": video_id.rsplit("_", 1)[-1], "problem": None, "revision": 0, "counts": None}
            try:
                timing(video_id)
                saved = read_saved(video_id)
                if saved is not None:
                    item["revision"], item["counts"] = saved.revision, reviews.view(saved)["counts"]
            except Unavailable as err:
                item["problem"] = str(err)
            out.append(item)
        return out

    @app.get("/api/videos/{video_id}")
    def get_video(video_id: str, user: str = Depends(current_user)):
        known(video_id)
        try:
            doc = open_review(video_id)
        except Unavailable as err:
            raise unavailable(err) from err
        return {"doc": doc.model_dump(), "view": reviews.view(doc)}

    @app.get("/api/videos/{video_id}/proxy")
    def get_proxy(video_id: str, user: str = Depends(current_user)):
        known(video_id)
        proxy = proxies_dir / f"{video_id}.mp4"
        if not proxy.exists():
            raise HTTPException(404, "No proxy; run make proxies")
        return FileResponse(proxy, media_type="video/mp4")

    @app.post("/api/videos/{video_id}/apply")
    def apply(video_id: str, body: ApplyRequest, user: str = Depends(current_user)):
        known(video_id)
        try:
            doc = checked(video_id, body.doc)
            new = reviews.apply_edit(doc, body.edit, user)
        except Unavailable as err:
            raise unavailable(err) from err
        except reviews.BlockedEdit as err:
            raise HTTPException(422, str(err))
        except (KeyError, TypeError, ValueError) as err:
            raise HTTPException(422, f"Malformed edit: {err}")
        return {"doc": new.model_dump(), "view": reviews.view(new)}

    @app.put("/api/videos/{video_id}")
    def save(video_id: str, body: SaveRequest, user: str = Depends(current_user)):
        known(video_id)
        try:
            doc = checked(video_id, body.doc)
            saved = read_saved(video_id)
        except Unavailable as err:
            raise unavailable(err) from err
        current = saved.revision if saved else 0
        if current != body.base_revision and not body.overwrite:
            raise HTTPException(409, {"conflict": {"revision": current, "saved_by": saved.saved_by if saved else None,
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
