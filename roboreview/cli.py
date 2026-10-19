"""roboreview command line.

    python -m roboreview.cli download [--count 2]   download sample videos from Hugging Face into egocentric_sample/
    python -m roboreview.cli frames [VIDEO_ID ...]  check each video's timing; store its frame count in its JSON
    python -m roboreview.cli review [--port 8000]   run the review app on http://127.0.0.1 (this machine only)
    python -m roboreview.cli add-user NAME          add a reviewer account (asks for the password)
    python -m roboreview.cli export [VIDEO_ID ...]  write approved subtasks to exports/<video_id>.jsonl
    python -m roboreview.cli ls-setup [--replace]   create the Label Studio project and import videos
    python -m roboreview.cli train                  learn the prelabeling model from approved reviews
    python -m roboreview.cli prelabel [VIDEO_ID ...] write model predictions for videos with no review yet
    python -m roboreview.cli report [VIDEO_ID ...]  score each review's prediction and count the reviewer's changes

review, export, train, prelabel and report take --root DIR to use another data folder (make demo: --root
examples). train and prelabel need the ML dependencies (make install-ml); report needs only numpy.
"""
import argparse
import getpass
import json
import os
import subprocess
import sys
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path

from . import reviews, video
from .labelstudio import build_task, load_prediction, setup_project, to_ls_prediction
from .library import ROOT, VIDEOS, prediction_for
from .models import PredictionFile, Taxonomy, live

DATASET = "builddotai/Egocentric-10K"
RELEASED_MODEL = ROOT / "models" / "shirt-packing-v1.pt"  # the trained model shipped in the repo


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
    from datasets.exceptions import DatasetNotFoundError
    from huggingface_hub.errors import GatedRepoError

    try:  # the stream fails at creation or on the first shard read, so both are inside
        saved = save_videos(stream(args.factory, args.worker).take(args.count), VIDEOS)
    except (DatasetNotFoundError, GatedRepoError) as err:
        sys.exit(f"Egocentric-10K is gated: accept its conditions at https://huggingface.co/datasets/{DATASET}, "
                 f"then run hf auth login or set HF_TOKEN ({type(err).__name__})")
    print(f"{len(saved)} new videos in {os.path.relpath(VIDEOS, ROOT)}/; next: make frames")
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
                 "(make loads it), or run: python -m roboreview.cli add-user NAME")
    print(f"roboreview review app: http://127.0.0.1:{args.port} (this machine only)")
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


def cmd_train(args) -> int:
    import numpy as np

    from . import features, head, segmenter
    from .segmenter import IGNORE

    try:
        taxonomy = reviews.read_model(args.taxonomy, Taxonomy)
    except (FileNotFoundError, reviews.LoadError) as err:
        sys.exit(f"{args.taxonomy.name} can't be read: {err}")
    names = segmenter.classes(taxonomy)
    labelled = []  # (video_id, num_frames, labels)
    for path in sorted((args.root / "reviews").glob("*.json")):
        try:
            doc = reviews.load(path)
        except reviews.LoadError as err:
            sys.exit(f"{path.name} can't be read: {err}; fix or move it, then train again")
        video_id = doc.video.video_id
        if not fnmatch(video_id, taxonomy.videos):
            print(f"{video_id}: not a {taxonomy.name} video ({taxonomy.videos}), not used")
            continue
        labels, unmapped = segmenter.labels_from_review(doc, taxonomy)
        for seg_id, text in unmapped:
            print(f"{video_id}: approved {seg_id} {text!r} is not a label in {args.taxonomy.name}, so it is not "
                  "used; split a merged step, fix its text, or add an alias")
        if (labels == IGNORE).all():
            print(f"{video_id}: no approved subtasks yet, not used")
            continue
        labelled.append((video_id, doc.video.num_frames, labels))
    if not labelled:
        sys.exit("no approved subtasks to learn from; approve some steps in make review first")
    try:
        feats = {v: features.load_or_extract(args.root, v, n) for v, n, _ in labelled}
    except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as err:
        sys.exit(f"features FAILED: {err}")

    # Held-out check: learn from the first 70% of each video's reviewed stretch, score the rest.
    splits = {}
    for video_id, _, labels in labelled:
        cut = int(0.7 * (np.flatnonzero(labels != IGNORE)[-1] + 1))
        train, test = labels.copy(), labels.copy()
        train[cut:], test[:cut] = IGNORE, IGNORE
        splits[video_id] = train, test
    model = head.fit([(feats[v], train) for v, (train, _) in splits.items()], len(names))
    priors = segmenter.fit_priors([train for train, _ in splits.values()], len(names))
    print("held out, the last 30% of each reviewed stretch (Edit and F1 leave out background):")
    for video_id, (_, test) in splits.items():
        probs = head.predict(model, feats[video_id])
        for how, pred in (("argmax", probs.argmax(axis=1)), ("viterbi", segmenter.decode(probs, priors))):
            s = segmenter.scores(pred, test)
            print(f"  {video_id} {how:7}  MoF {s['MoF']:5.1f}  Edit {s['Edit']:5.1f}  "
                  f"F1@10/25/50 {s['F1@10']:5.1f} {s['F1@25']:5.1f} {s['F1@50']:5.1f}  "
                  f"({int((test != IGNORE).sum())} steps)")

    all_labels = [labels for _, _, labels in labelled]
    model = head.fit([(feats[v], labels) for v, _, labels in labelled], len(names))
    priors = segmenter.fit_priors(all_labels, len(names))
    print("training steps per class (7.5 steps a second):")
    for name, steps in zip(names, priors["steps"]):
        print(f"  {int(steps):6d}  {name}")
    unseen = [name for name, steps in zip(names, priors["steps"]) if steps == 0]
    if unseen:
        print(f"never predicted until approved examples exist: {'; '.join(unseen)}")
    out = args.out or args.root / "models" / f"{segmenter.MODEL}.pt"
    head.save(out, model, {"taxonomy": taxonomy.model_dump(), "priors": priors, "encoder": features.ENCODER,
                           "trained_on": [v for v, _, _ in labelled], "trained_at": reviews.now(),
                           "steps": int(sum((labels != IGNORE).sum() for labels in all_labels))})
    print(f"model -> {os.path.relpath(out, ROOT)}; next: make prelabel")
    return 0


def prelabel_blocker(root: Path, video_id: str) -> str | None:
    """Why prelabel must not write predictions for this video, or None. Only an earlier prediction of this
    model may be replaced: no review was saved from it, since the video has no reviews file."""
    from .segmenter import MODEL

    if (root / "reviews" / f"{video_id}.json").exists():
        return f"reviews/{video_id}.json exists and the app opens that instead; move it aside to review new predictions"
    others = [p.name for p in sorted((root / "predictions").glob(f"{video_id}.*.json"))
              if p.name != f"{video_id}.{MODEL}.json"]
    if others:
        return f"predictions/{others[0]} exists and the app opens one prediction file per video; move it aside first"
    return None


def cmd_prelabel(args) -> int:
    from . import segmenter

    model_path = args.model or args.root / "models" / f"{segmenter.MODEL}.pt"
    if not model_path.exists():
        hint = (f'use the released one: make prelabel ARGS="--model {os.path.relpath(RELEASED_MODEL, ROOT)}", '
                "or train your own with make train" if args.model is None and RELEASED_MODEL.exists()
                else "run make train first")
        sys.exit(f"no model at {os.path.relpath(model_path, ROOT)}; {hint}")
    from . import features, head  # torch

    model, meta = head.load(model_path)
    print(f"model: {os.path.relpath(model_path, ROOT)}")
    taxonomy = Taxonomy.model_validate(meta["taxonomy"])
    videos_dir, out_dir = args.root / "egocentric_sample", args.root / "predictions"
    video_ids = args.video_ids or sorted(p.stem for p in videos_dir.glob("*.mp4") if fnmatch(p.stem, taxonomy.videos))
    failed = 0
    for video_id in video_ids:
        src = videos_dir / f"{video_id}.mp4"
        info = video.read_timing(src) if src.exists() else None
        reason = ("not found in egocentric_sample/" if not src.exists()
                  else "frames not checked yet; run make frames" if info is None
                  else prelabel_blocker(args.root, video_id))
        if reason:
            print(f"{video_id}: skipped, {reason}")
            failed += bool(args.video_ids)  # a video asked for by name is never skipped quietly
            continue
        try:
            feats = features.load_or_extract(args.root, video_id, info["num_frames"])
        except (ValueError, subprocess.CalledProcessError) as err:
            print(f"{video_id}: FAILED: {err}")
            failed += 1
            continue
        probs = head.predict(model, feats)
        version = (f"{meta['encoder']} features, TCN head trained {meta['trained_at'][:10]} on "
                   f"{meta['steps']} reviewed steps of {', '.join(meta['trained_on'])}")
        pred = segmenter.prediction(video_id, segmenter.decode(probs, meta["priors"]), probs, taxonomy,
                                    info["num_frames"], version)
        name = f"{video_id}.{segmenter.MODEL}.json"
        doc = reviews.from_prediction(pred, info["num_frames"], info["fps"], name)
        broken = [s for s in doc.segments if s.validation_error]
        if broken:
            print(f"{video_id}: FAILED, the prediction breaks a hierarchy rule: {broken[0].id} {broken[0].validation_error}")
            failed += 1
            continue
        out_dir.mkdir(exist_ok=True)
        out, replaced = out_dir / name, (out_dir / name).exists()
        tmp = out.with_name(f".{name}.tmp")
        tmp.write_text(pred.model_dump_json(indent=1))
        tmp.replace(out)
        n = Counter(s.level for s in pred.segments)
        print(f"{video_id}: {n['cycle']} cycles, {n['episode']} episodes, {n['subtask']} subtasks -> "
              f"predictions/{name}{' (replaced)' if replaced else ''}")
    return 1 if failed else 0


def report_video(doc, args, taxonomy) -> bool:
    """Print one review's scores and changes; False if its prediction can't be scored."""
    from . import segmenter

    video_id, made_from = doc.video.video_id, doc.prediction_set
    label = lambda text: segmenter.class_of(taxonomy).get(segmenter.normalize(text), segmenter.normalize(text))
    pred_path = args.prediction or (made_from and args.root / "predictions" / made_from.file)
    shown = os.path.relpath(pred_path, args.root) if pred_path else None
    if pred_path is None:
        print(f"{video_id}: review revision {doc.revision}, not made from a prediction file; "
              "pass --prediction FILE to score one")
    elif not pred_path.exists():
        print(f"{video_id}: FAILED, {shown} not found; move it back or pass --prediction FILE")
        return False
    else:
        try:
            pred = reviews.read_model(pred_path, PredictionFile)
        except reviews.LoadError as err:
            print(f"{video_id}: FAILED, {shown} can't be read: {err}")
            return False
        if pred.video_id != video_id:
            print(f"{video_id}: FAILED, {shown} is a prediction for {pred.video_id}")
            return False
        if any(s.end_frame > doc.video.num_frames for s in pred.segments):
            print(f"{video_id}: FAILED, {shown} has segments past frame {doc.video.num_frames}, the video's end")
            return False
        origin = f"made from {made_from.file}" if made_from else "not made from a prediction file"
        source = f"{origin}, scoring {shown}" if args.prediction else "made from this prediction"
        print(f"{video_id}: review revision {doc.revision}, {source}")
        print(f"  prediction  {shown} ({pred.model})")
        print(f"  version     {pred.version}")
        if made_from and not args.prediction and (pred.model, pred.version) != (made_from.model, made_from.version):
            print(f"  WARNING: the review was made from {made_from.model} {made_from.version!r}; this file is "
                  f"{pred.model} {pred.version!r}, so it may have been replaced since")
        truth, unmapped = segmenter.labels_from_review(doc, taxonomy)
        predicted, unlisted = segmenter.prediction_labels(pred, taxonomy, doc.video.num_frames)
        known = truth != segmenter.IGNORE
        if not known.any():
            print("  nothing approved yet; not scored")
        else:
            s = segmenter.scores(predicted, truth)
            print(f"  MoF {s['MoF']:5.1f}  Edit {s['Edit']:5.1f}  F1@10/25/50 {s['F1@10']:5.1f} {s['F1@25']:5.1f} "
                  f"{s['F1@50']:5.1f}  ({int(known.sum())} steps)")
            pending = sum(1 for x in live(doc.segments) if x.level in ("subtask", "other") and x.review.status == "pending")
            if pending:
                print(f"  partial: scored {int(known.sum())} of {len(truth)} steps; {pending} subtasks pending")
            print("  recall by step:")
            for c, name in enumerate(segmenter.classes(taxonomy)):
                n = int((known & (truth == c)).sum())
                recall = f"{100 * float((predicted[known & (truth == c)] == c).mean()):5.1f}" if n else "    -"
                print(f"    {recall}  {name}  ({n} steps)")
        if unmapped:
            print(f"  not scored: {len(unmapped)} approved subtasks with text not on the list")
        if unlisted:
            print(f"  {len(unlisted)} predicted subtasks with text not on the list, scored as wrong")
    c = reviews.changes(doc, label)
    if c["predicted"]:
        shift = f", median {c['shift_s']:.1f} s" if c["shift_s"] is not None else ""
        print(f"  changes to the {c['predicted']} predicted subtasks"
              f"{f' of {made_from.file}' if made_from else ''}: approved as predicted {c['as_predicted']}, "
              f"edited {c['edited']} (edges moved {c['edges_moved']}{shift}; renamed {c['renamed']}), "
              f"deleted {c['deleted']}, replaced {c['replaced']}, rejected {c['rejected']}, pending {c['pending']}; "
              f"added {c['added']}, pieces of splits and merges {c['pieces']}")
    return True


def cmd_report(args) -> int:
    try:
        taxonomy = reviews.read_model(args.taxonomy, Taxonomy)
    except (FileNotFoundError, reviews.LoadError) as err:
        sys.exit(f"{args.taxonomy.name} can't be read: {err}")
    reviews_dir = args.root / "reviews"
    paths = [reviews_dir / f"{v}.json" for v in args.video_ids] or sorted(reviews_dir.glob("*.json"))
    if not paths:
        shown = reviews_dir.relative_to(ROOT) if reviews_dir.is_relative_to(ROOT) else reviews_dir
        sys.exit(f"no reviews in {shown}; the published example is under --root examples")
    failed = 0
    for path in paths:
        try:
            doc = reviews.load(path)
        except FileNotFoundError:
            print(f"{path.stem}: FAILED, no review at {os.path.relpath(path, args.root)}")
            failed += 1
            continue
        except reviews.LoadError as err:
            print(f"{path.name}: FAILED, can't be read: {err}")
            failed += 1
            continue
        if not fnmatch(doc.video.video_id, taxonomy.videos):
            print(f"{doc.video.video_id}: not a {taxonomy.name} video ({taxonomy.videos}), skipped")
            failed += bool(args.video_ids)  # a video asked for by name is never skipped quietly
            continue
        failed += not report_video(doc, args, taxonomy)
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="roboreview")
    sub = parser.add_subparsers(dest="command", required=True)
    data_root = argparse.ArgumentParser(add_help=False)
    data_root.add_argument("--root", type=lambda p: Path(p).resolve(), default=ROOT,
                      help="data folder holding egocentric_sample/, predictions/ and reviews/ (default: the repo)")
    d = sub.add_parser("download", help=f"download sample videos from {DATASET} into egocentric_sample/")
    d.add_argument("--factory", default="factory_002", help="dataset folder (default: factory_002)")
    d.add_argument("--worker", default="worker_007", help="worker folder in it (default: worker_007)")
    d.add_argument("--count", type=int, default=2, help="how many videos (default: 2, about 600 MB each)")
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
    t = sub.add_parser("train", parents=[data_root], help="learn the prelabeling model from approved subtasks")
    t.add_argument("--taxonomy", type=lambda p: Path(p).resolve(), default=ROOT / "taxonomies" / "shirt-packing.json",
                   help="the label list (default: taxonomies/shirt-packing.json)")
    t.add_argument("--out", type=lambda p: Path(p).resolve(), help="default: models/vjepa21-tcn.pt in the data folder")
    t.set_defaults(func=cmd_train)
    p = sub.add_parser("prelabel", parents=[data_root], help="write model predictions for videos with no review yet")
    p.add_argument("video_ids", nargs="*",
                   help="default: every video the model's taxonomy covers (its videos pattern); reviewed ones are skipped")
    p.add_argument("--model", type=lambda p: Path(p).resolve(), help="default: models/vjepa21-tcn.pt in the data folder")
    p.set_defaults(func=cmd_prelabel)
    rp = sub.add_parser("report", parents=[data_root],
                        help="score each review's prediction file and count what the reviewer changed")
    rp.add_argument("video_ids", nargs="*", help="default: every reviews/*.json in the data folder")
    rp.add_argument("--prediction", type=lambda p: Path(p).resolve(),
                    help="score this prediction file instead of the one the review was made from (path from the "
                         "current folder; needs exactly one VIDEO_ID)")
    rp.add_argument("--taxonomy", type=lambda p: Path(p).resolve(), default=ROOT / "taxonomies" / "shirt-packing.json",
                    help="the label list (default: taxonomies/shirt-packing.json)")
    rp.set_defaults(func=cmd_report)
    args = parser.parse_args()
    if args.command == "report" and args.prediction and len(args.video_ids) != 1:
        rp.error("--prediction scores one review: name exactly one VIDEO_ID")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
