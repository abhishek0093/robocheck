"""egoreview command line.

    python -m egoreview.cli proxy [VIDEO_ID ...]   make browser-playable proxies (and their frame-count sidecars)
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
from .library import PROXIES, REVIEWS, ROOT, VIDEOS, prediction_for


def cmd_proxy(args) -> int:
    video_ids = args.video_ids or sorted(p.stem for p in VIDEOS.glob("*.mp4"))
    PROXIES.mkdir(exist_ok=True)
    failed = 0
    for video_id in video_ids:
        src, dst = VIDEOS / f"{video_id}.mp4", PROXIES / f"{video_id}.mp4"
        if dst.exists() and video.read_sidecar(dst) is not None:
            print(f"{video_id}: proxy exists, skipped")
            continue
        if dst.exists():
            try:
                print(f"{video_id}: {video.backfill_sidecar(dst)} frames, sidecar written for the existing proxy")
            except (ValueError, subprocess.CalledProcessError) as err:
                print(f"{video_id}: FAILED: {err}")
                failed += 1
            continue
        try:
            print(f"{video_id}: {video.make_proxy(src, dst)} frames, proxy ready")
        except (ValueError, RuntimeError, subprocess.CalledProcessError, FileNotFoundError) as err:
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
    for proxy in sorted(PROXIES.glob("*.mp4")):
        video_id = proxy.stem
        meta = json.loads((VIDEOS / f"{video_id}.json").read_text())
        meta["num_frames"] = video.count_frames(proxy)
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
        tasks.append(build_task(video_id, f"proxies/{proxy.name}", meta, prediction))
    if not tasks:
        sys.exit("no proxies found; run: make proxies")

    result = setup_project(client, args.title, PROXIES, tasks, args.replace)
    print(f"project {result['project_id']}: imported {result['imported'] or 'nothing'}")
    if result["skipped"]:
        print(f"already imported, left untouched: {result['skipped']} (use --replace to re-import; this deletes review work)")
    return 0


def cmd_review(args) -> int:
    import uvicorn

    from .accounts import Accounts
    from .server import create_app

    accounts = Accounts(ROOT / "app.db")
    if not accounts.has_users():
        username, password = os.environ.get("REVIEW_USERNAME"), os.environ.get("REVIEW_PASSWORD")
        if not username or not password:
            sys.exit("No reviewer account yet. Set REVIEW_USERNAME and REVIEW_PASSWORD in .env "
                     "(make loads it), or run: python -m egoreview.cli add-user NAME")
        accounts.add_user(username, password)
        print(f"created reviewer account {username!r} from .env")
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
    for path in paths:
        doc = reviews.load(path)
        rows, skipped = reviews.export_rows(doc)
        out = out_dir / f"{doc.video.video_id}.jsonl"
        out.write_text("".join(json.dumps(r) + "\n" for r in rows))
        print(f"{doc.video.video_id}: {len(rows)} subtasks -> {out.relative_to(ROOT)}; "
              f"skipped {len(skipped['skipped_parent'])} approved subtasks whose episode is not approved, "
              f"{len(skipped['flagged'])} with validation errors")
        if args.verbose:
            for kind, ids in skipped.items():
                if ids:
                    print(f"  {kind}: {', '.join(ids)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="egoreview")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("proxy", help="make browser-playable proxies of the sample videos")
    p.add_argument("video_ids", nargs="*", help="default: every video in egocentric_sample/")
    p.set_defaults(func=cmd_proxy)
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
