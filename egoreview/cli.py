"""egoreview command line.

    python -m egoreview.cli frames [VIDEO_ID ...]  check each video's timing; store its frame count in its JSON
    python -m egoreview.cli review [--port 8000]   run the review app on http://127.0.0.1 (this machine only)
    python -m egoreview.cli add-user NAME          add a reviewer account (asks for the password)
    python -m egoreview.cli export [VIDEO_ID ...]  write approved subtasks to exports/<video_id>.jsonl
    python -m egoreview.cli ls-setup [--replace]   create the Label Studio project and import videos
"""
import argparse
import getpass
import json
import os
import subprocess
import sys

from . import reviews, video
from .labelstudio import build_task, load_prediction, setup_project, to_ls_prediction
from .library import REVIEWS, ROOT, VIDEOS, prediction_for


def cmd_frames(args) -> int:
    video_ids = args.video_ids or sorted(p.stem for p in VIDEOS.glob("*.mp4"))
    failed = 0
    for video_id in video_ids:
        src = VIDEOS / f"{video_id}.mp4"
        try:
            if video.read_timing(src) is not None:
                print(f"{video_id}: frames already checked, skipped")
                continue
            print(f"{video_id}: {video.write_timing(src)} frames, ready")
        except (ValueError, subprocess.CalledProcessError, FileNotFoundError) as err:
            print(f"{video_id}: FAILED: {err}")
            failed += 1
    return 1 if failed else 0


def cmd_ls_setup(args) -> int:
    from label_studio_sdk import LabelStudio

    token = os.environ.get("LABEL_STUDIO_USER_TOKEN")
    if not token:
        sys.exit("LABEL_STUDIO_USER_TOKEN is not set; run through make (it loads .env) or export it")
    client = LabelStudio(base_url=os.environ.get("LABEL_STUDIO_URL", "http://localhost:8080"), api_key=token)

    tasks = []
    for src in sorted(VIDEOS.glob("*.mp4")):
        video_id = src.stem
        if video.read_timing(src) is None:
            print(f"{video_id}: skipped, frames not checked yet (run make frames)")
            continue
        meta = json.loads(video.meta_path(src).read_text())
        prediction = None
        try:
            pred_path = prediction_for(video_id)
        except ValueError as err:
            sys.exit(str(err))
        if pred_path:
            prediction, problems = to_ls_prediction(load_prediction(pred_path), meta["num_frames"])
            print(f"{video_id}: {len(prediction['result'])} prediction results from {pred_path.name}")
            for problem in problems:
                print(f"  flagged {problem}")
        tasks.append(build_task(video_id, f"egocentric_sample/{src.name}", meta, prediction))
    if not tasks:
        sys.exit("no checked videos found; run: make frames")

    result = setup_project(client, args.title, VIDEOS, tasks, args.replace)
    print(f"project {result['project_id']}: imported {result['imported'] or 'nothing'}")
    if result["skipped"]:
        print(f"already imported, left untouched: {result['skipped']} (use --replace to re-import; this deletes review work)")
    return 0


def cmd_review(args) -> int:
    import uvicorn

    from .accounts import Accounts
    from .server import create_app

    accounts = Accounts(ROOT / "app.db")
    username, password = os.environ.get("REVIEW_USERNAME"), os.environ.get("REVIEW_PASSWORD")
    if username and password:
        status = accounts.sync_user(username, password)
        if status != "unchanged":
            print(f"reviewer account {username!r} from .env: {status}")
    elif not accounts.has_users():
        sys.exit("No reviewer account yet. Set REVIEW_USERNAME and REVIEW_PASSWORD in .env "
                 "(make loads it), or run: python -m egoreview.cli add-user NAME")
    print(f"egoreview review app: http://127.0.0.1:{args.port} (this machine only)")
    uvicorn.run(create_app(ROOT, accounts), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def cmd_add_user(args) -> int:
    from .accounts import Accounts

    password = getpass.getpass(f"password for {args.username}: ")
    if password != getpass.getpass("again: "):
        sys.exit("passwords differ; nothing changed")
    try:
        Accounts(ROOT / "app.db").add_user(args.username, password)
    except Exception as err:  # sqlite3.IntegrityError for an existing name, ValueError for empty input
        sys.exit(f"could not add {args.username!r}: {err}")
    print(f"added reviewer {args.username!r}")
    return 0


def cmd_export(args) -> int:
    paths = [REVIEWS / f"{v}.json" for v in args.video_ids] or sorted(REVIEWS.glob("*.json"))
    if not paths:
        sys.exit("no reviews yet; review and save a video first")
    out_dir = ROOT / "exports"
    out_dir.mkdir(exist_ok=True)
    failed = 0
    for path in paths:
        try:  # a bad file is reported and the others still export
            doc = reviews.load(path)
        except FileNotFoundError:
            print(f"{path.name}: FAILED, not found; review and save that video first")
            failed += 1
            continue
        except reviews.LoadError as err:
            print(f"{path.name}: FAILED, can't be read: {err}")
            failed += 1
            continue
        rows, skipped = reviews.export_rows(doc)
        out = out_dir / f"{doc.video.video_id}.jsonl"
        out.write_text("".join(json.dumps(r) + "\n" for r in rows))
        print(f"{doc.video.video_id}: {len(rows)} subtasks -> {out.relative_to(ROOT)}; "
              f"skipped {len(skipped['skipped_parent'])} approved subtasks whose episode is not approved, "
              f"{len(skipped['flagged'])} with validation errors, {len(skipped['idle'])} idle")
        if args.verbose:
            for kind, ids in skipped.items():
                if ids:
                    print(f"  {kind}: {', '.join(ids)}")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="egoreview")
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("frames", help="check each video's timing and store its frame count in its metadata JSON")
    f.add_argument("video_ids", nargs="*", help="default: every video in egocentric_sample/")
    f.set_defaults(func=cmd_frames)
    s = sub.add_parser("ls-setup", help="create the Label Studio project and import videos with predictions")
    s.add_argument("--title", default="Egocentric review")
    s.add_argument("--replace", action="store_true", help="re-import videos that already have a task (deletes their review work)")
    s.set_defaults(func=cmd_ls_setup)
    r = sub.add_parser("review", help="run the review app on 127.0.0.1")
    r.add_argument("--port", type=int, default=8000)
    r.set_defaults(func=cmd_review)
    u = sub.add_parser("add-user", help="add a reviewer account")
    u.add_argument("username")
    u.set_defaults(func=cmd_add_user)
    e = sub.add_parser("export", help="write approved subtasks under approved episodes as JSONL")
    e.add_argument("video_ids", nargs="*", help="default: every reviews/*.json")
    e.add_argument("--verbose", action="store_true", help="list the ids of skipped subtasks")
    e.set_defaults(func=cmd_export)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
