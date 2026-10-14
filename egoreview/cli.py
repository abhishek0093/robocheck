"""egoreview command line.

    python -m egoreview.cli download [--count 3]   download sample videos from Hugging Face into egocentric_sample/
    python -m egoreview.cli frames [VIDEO_ID ...]  check each video's timing; store its frame count in its JSON
    python -m egoreview.cli review [--port 8000]   run the review app on http://127.0.0.1 (this machine only)
    python -m egoreview.cli add-user NAME          add a reviewer account (asks for the password)
    python -m egoreview.cli export [VIDEO_ID ...]  write approved subtasks to exports/<video_id>.jsonl
    python -m egoreview.cli ls-setup [--replace]   create the Label Studio project and import videos

review and export take --root DIR to use another data folder (make demo: --root examples).
"""
import argparse
import getpass
import json
import os
import subprocess
import sys
from pathlib import Path

from . import reviews, video
from .labelstudio import build_task, load_prediction, setup_project, to_ls_prediction
from .library import ROOT, VIDEOS, prediction_for

DATASET = "builddotai/Egocentric-10K"


def save_videos(examples, out_dir: Path) -> list[str]:
    """Write each dataset example as <key>.mp4 and <key>.json in out_dir, keeping videos already there.

    The video is written to <key>.mp4.part and renamed when complete, so an interrupted download
    never leaves a short .mp4 that looks finished.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for ex in examples:
        key = ex["__key__"].split("/")[-1]
        target = out_dir / f"{key}.mp4"
        if target.exists() and target.stat().st_size > 0:
            print(f"{key}: already downloaded, skipped")
            continue
        part = out_dir / f"{key}.mp4.part"
        part.write_bytes(ex["mp4"])
        part.replace(target)
        (out_dir / f"{key}.json").write_text(json.dumps(ex["json"], indent=2))
        print(f"{key}: saved, {ex['json']['duration_sec']:.0f} s")
        saved.append(key)
    return saved


def stream(factory: str, worker: str):
    """One worker's videos from Egocentric-10K, streamed: only that worker's shards are read."""
    from datasets import Features, Value, load_dataset

    features = Features({
        "mp4": Value("binary"),
        "json": {
            "factory_id": Value("string"), "worker_id": Value("string"),
            "video_index": Value("int64"), "duration_sec": Value("float64"),
            "width": Value("int64"), "height": Value("int64"),
            "fps": Value("float64"), "size_bytes": Value("int64"),
            "codec": Value("string"),
        },
        "__key__": Value("string"),
        "__url__": Value("string"),
    })
    return load_dataset(DATASET, data_files=[f"{factory}/workers/{worker}/*.tar"],
                        split="train", streaming=True, features=features)


def cmd_download(args) -> int:
    saved = save_videos(stream(args.factory, args.worker).take(args.count), VIDEOS)
    print(f"{len(saved)} new videos in {VIDEOS.relative_to(ROOT)}/; next: make frames")
    return 0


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
    app = create_app(args.root, accounts, web_dir=ROOT / "web" / "dist")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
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
    reviews_dir = args.root / "reviews"
    paths = [reviews_dir / f"{v}.json" for v in args.video_ids] or sorted(reviews_dir.glob("*.json"))
    if not paths:
        sys.exit("no reviews yet; review and save a video first")
    out_dir = args.root / "exports"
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
        print(f"{doc.video.video_id}: {len(rows)} subtasks -> {os.path.relpath(out, ROOT)}; "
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
    data_root = argparse.ArgumentParser(add_help=False)
    data_root.add_argument("--root", type=lambda p: Path(p).resolve(), default=ROOT,
                      help="data folder holding egocentric_sample/, predictions/ and reviews/ (default: the repo)")
    d = sub.add_parser("download", help=f"download sample videos from {DATASET} into egocentric_sample/")
    d.add_argument("--factory", default="factory_002", help="dataset folder (default: factory_002)")
    d.add_argument("--worker", default="worker_007", help="worker folder in it (default: worker_007)")
    d.add_argument("--count", type=int, default=3, help="how many videos (about 600 MB each)")
    d.set_defaults(func=cmd_download)
    f = sub.add_parser("frames", help="check each video's timing and store its frame count in its metadata JSON")
    f.add_argument("video_ids", nargs="*", help="default: every video in egocentric_sample/")
    f.set_defaults(func=cmd_frames)
    s = sub.add_parser("ls-setup", help="create the Label Studio project and import videos with predictions")
    s.add_argument("--title", default="Egocentric review")
    s.add_argument("--replace", action="store_true", help="re-import videos that already have a task (deletes their review work)")
    s.set_defaults(func=cmd_ls_setup)
    r = sub.add_parser("review", parents=[data_root], help="run the review app on 127.0.0.1")
    r.add_argument("--port", type=int, default=8000)
    r.set_defaults(func=cmd_review)
    u = sub.add_parser("add-user", help="add a reviewer account")
    u.add_argument("username")
    u.set_defaults(func=cmd_add_user)
    e = sub.add_parser("export", parents=[data_root], help="write approved subtasks under approved episodes as JSONL")
    e.add_argument("video_ids", nargs="*", help="default: every reviews/*.json in the data folder")
    e.add_argument("--verbose", action="store_true", help="list the ids of skipped subtasks")
    e.set_defaults(func=cmd_export)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
