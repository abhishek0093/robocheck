"""robocheck command line.

    python -m robocheck.cli review [--port 8000]   run the review app on http://127.0.0.1 (this machine only)
    python -m robocheck.cli add-user NAME          add a reviewer account (asks for the password)
    python -m robocheck.cli import-lerobot DIR --camera KEY  write an episode record for each downloaded episode
    python -m robocheck.cli import-labels DATASET --camera KEY  draw a seeded sample of labelled episodes to review
    python -m robocheck.cli audit OWNER/NAME --spot-checked N --disagreements M  write the dataset's audit page
                                                   and its reviewed labels (sidecar parquet)
    python -m robocheck.cli apply-labels DIR SIDECAR --out NEW  write reviewed labels into a new folder in DIR's layout
    python -m robocheck.cli frames [VIDEO_ID ...]  check each episode record against its video file again
    python -m robocheck.cli export [VIDEO_ID ...]  write approved subtasks to exports/<video_id>.jsonl
    python -m robocheck.cli update OWNER/NAME --task NAME  learn from a task's finished reviews (Update model)
    python -m robocheck.cli use-model FILE         add a shared model for an imported task and draft with it
    python -m robocheck.cli from-videos DIR OWNER/NAME --task NAME  set a folder of videos up as an unlabelled dataset
    python -m robocheck.cli label OWNER/NAME --task NAME  draft labels with an AI model that follows your guide
    python -m robocheck.cli save-key [--server URL] save an AI service's key, outside the repo
    python -m robocheck.cli train                  learn the prelabeling model from approved reviews
    python -m robocheck.cli prelabel [VIDEO_ID ...] write model predictions for videos with no review yet
    python -m robocheck.cli report [VIDEO_ID ...]  score each review's prediction and count the reviewer's changes

Those that read the data folder take --root DIR to use another one. import-labels, export and update take --task NAME for
one task of a dataset. train and report take --taxonomy FILE, a label list written by hand. update, use-model, train and
prelabel need the ML dependencies (make install-ml), label needs make install-label; report needs only numpy.
"""
import argparse
import getpass
import json
import os
import re
import subprocess
import sys
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path

from . import library, llm, reviews, video
from .library import ROOT
from .models import PredictionFile, Taxonomy, live
from .tasks import write_atomic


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
                 "(make loads it), or run: python -m robocheck.cli add-user NAME")
    print(f"robocheck review app: http://127.0.0.1:{args.port} (this machine only)")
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


def cmd_frames(args) -> int:
    """Check every episode record against its video file, as the import does: for a record written by hand, or a
    file downloaded again since."""
    video_ids = args.video_ids or library.video_ids(args.root)
    if not video_ids:
        sys.exit(f"no episodes in {library.EPISODES}/ yet; import a LeRobot dataset first (make import)")
    failed, checked = 0, {}
    for video_id in video_ids:
        try:
            record = library.read_record(args.root, video_id)
            if record is None:
                raise ValueError(f"no episode record {library.EPISODES}/{video_id}.json")
            video.check_episode(args.root, record, checked)
            print(f"{video_id}: frames [{record.start_frame}, {record.start_frame + record.num_frames}) of "
                  f"{record.file} at {record.fps:g} fps, ready")
        except (ValueError, subprocess.CalledProcessError) as err:
            print(f"{video_id}: FAILED: {err}")
            failed += 1
    return 1 if failed else 0


def cmd_import(args) -> int:
    """Write episodes/<video_id>.json for each downloaded episode of a LeRobot v3 dataset, after checking its file, and
    add it to its task, so it has an Overview."""
    from . import lerobot, tasks

    try:
        found, problems, missing = lerobot.records(args.root, args.dataset, args.camera,
                                                   set(args.episodes) if args.episodes else None)
    except (ValueError, FileNotFoundError, subprocess.CalledProcessError) as err:
        sys.exit(f"import FAILED: {err}")
    out_dir = args.root / library.EPISODES
    out_dir.mkdir(exist_ok=True)
    for video_id, record in found.items():
        path = out_dir / f"{video_id}.json"
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(record.model_dump_json(indent=1, exclude_none=True))
        tmp.replace(path)
    by_task: dict[tuple, dict[int, str]] = {}
    for video_id, r in found.items():
        by_task.setdefault((r.dataset, r.task, r.camera), {})[r.episode_index] = video_id
    for (dataset, task, camera), episodes in by_task.items():
        tasks.add(args.root, dataset, task, camera, episodes)
    print(f"{len(found)} episodes -> {library.EPISODES}/" + (f"; {missing} not downloaded, left out" if missing else ""))
    for problem in problems:
        print(f"  FAILED, {problem}")
    return 1 if problems else 0


def import_episode(root: Path, vid: str, record, starts: list, revision: str) -> tuple[int, bool]:
    """Set one labelled episode up for review. Returns how many labels could not be shown, and whether a saved review
    kept its predictions/ file as it was."""
    from . import lerobot

    subtasks, notes = lerobot.spans_from_starts(starts, record.fps, record.num_frames)
    pred = lerobot.episode_prediction(vid, record, subtasks, lerobot.SOURCE, revision).model_dump_json(indent=1)
    write_atomic(root / library.EPISODES / f"{vid}.json", record.model_dump_json(indent=1, exclude_none=True))
    write_atomic(root / "imports" / f"{vid}.{lerobot.SOURCE}.json", pred)
    skipped = root / "imports" / f"{vid}.{lerobot.SOURCE}.skipped.json"
    if notes:
        write_atomic(skipped, json.dumps(notes, indent=1))
    elif skipped.exists():
        skipped.unlink()
    reviewed = (root / "reviews" / f"{vid}.json").exists()
    if not reviewed:  # never replace the file a saved review was made from
        write_atomic(root / "predictions" / f"{vid}.{lerobot.SOURCE}.json", pred)
    return sum(not n["kept"] for n in notes), reviewed


def import_task(args, dataset_dir: Path, info: dict, fetch, revision: str) -> int:
    """import-labels --task: episodes of one task, added to its task file (tasks.py)."""
    from . import lerobot, tasks

    dataset = lerobot.checked_dataset(args.root, dataset_dir, info, args.camera)[1]
    before = tasks.load(args.root, tasks.key(dataset, args.task, args.camera))
    have = {e.episode_index for e in before.episodes} if before else set()
    size = args.sample if args.sample is not None else 0 if args.unlabelled else 16
    found, refused = lerobot.task_sample(args.root, dataset_dir, info, fetch, args.camera, args.task, args.episodes,
                                         size, args.unlabelled, args.seed, have)
    shown = kept = 0
    for vid, record, starts in found:
        if starts:
            hidden, reviewed = import_episode(args.root, vid, record, starts, revision)
            shown, kept = shown + hidden, kept + reviewed
        else:
            write_atomic(args.root / library.EPISODES / f"{vid}.json", record.model_dump_json(indent=1, exclude_none=True))
    task = tasks.add(args.root, dataset, args.task, args.camera, {r.episode_index: vid for vid, r, _ in found},
                     args.labels_by, revision)
    bare = sum(not starts for _, _, starts in found)
    print(f"{len(found)} episodes of {args.task!r} from {dataset} at {revision}"
          + (f", {bare} of them with no labels" if bare else "") + f"; {len(task.episodes)} imported in all")
    if args.episodes is None and len(found) < size + args.unlabelled:
        print(f"  only {len(found)} of the {size + args.unlabelled} asked for could be drawn")
    for line in refused:
        print(f"  refused {line}")
    if shown:
        print(f"  {shown} labels could not be shown (listed in imports/*.skipped.json)")
    if kept:
        print(f"  {kept} episodes already have a saved review; their predictions/ file was left as it was")
    print(f"  labels written by: {task.labels_by} (change it with --labels-by people or --labels-by machine)")
    print("next: make review")
    return 0


def cmd_import_labels(args) -> int:
    """Set a LeRobot dataset's labelled episodes up for review: with --task, episodes of one task for the learning loop;
    without, a seeded sample of the whole dataset for the audit (eng D15). Each gets its record, its labels untouched in
    imports/<video_id>.dataset.json with the labels that could not be shown as given in .skipped.json, and a copy for
    the app in predictions/. The audit's draw is kept in imports/<dataset>.sample.json."""
    from . import lerobot, tasks

    if args.task is None and (args.episodes or args.unlabelled or args.labels_by):
        sys.exit("import-labels FAILED: --episodes, --unlabelled and --labels-by need --task")
    if args.revision is None:  # a later import of a task stays on the commit of the first
        known = tasks.load(args.root, tasks.key(args.dataset, args.task, args.camera)) if args.task else None
        args.revision = known.revision if known and known.revision not in (None, "local") else "main"

    local = Path(args.dataset).expanduser()
    try:
        if local.is_dir():
            dataset_dir, revision = Path(os.path.abspath(local)), "local"  # not resolved: a link keeps its place
            fetch = lerobot.local_source(dataset_dir)
        else:
            if args.dataset.count("/") != 1:
                sys.exit(f"import-labels FAILED: {args.dataset} is neither a folder nor a Hub dataset id like owner/name")
            dataset_dir = args.root / "downloads" / args.dataset
            fetch, revision = lerobot.hub_source(args.dataset, args.revision, dataset_dir)
        info = json.loads(fetch("meta/info.json").read_text())
        note = lerobot.label_layout(info, args.dataset)
        if note:
            print(f"note: {note}")
        if args.task is not None:
            return import_task(args, dataset_dir, info, fetch, revision)
        args.sample = 30 if args.sample is None else args.sample
        sample, draw = lerobot.sample_labelled(args.root, dataset_dir, info, fetch, args.camera, args.sample, args.seed)
    except (ValueError, OSError, subprocess.CalledProcessError) as err:
        # OSError includes Hub download errors; files already fetched stay in downloads/, so a re-run resumes
        sys.exit(f"import-labels FAILED: {err}")
    for vid, _, _ in sample:
        blocker = [p.name for p in sorted((args.root / "predictions").glob(f"{vid}.*.json"))
                   if p.name != f"{vid}.{lerobot.SOURCE}.json"]
        if blocker:
            sys.exit(f"import-labels FAILED: predictions/{blocker[0]} exists and the app opens one prediction file per "
                     "episode; move it aside first")
    shown = kept = 0
    for vid, record, starts in sample:
        hidden, reviewed = import_episode(args.root, vid, record, starts, revision)
        shown, kept = shown + hidden, kept + reviewed
    name = draw["dataset"]
    write_atomic(args.root / "imports" / f"{name.replace('/', '__')}.sample.json",
               json.dumps({**draw, "revision": revision, "sampled": [vid for vid, _, _ in sample]}, indent=1))
    results = Counter(step["result"] for step in draw["walk"])
    cov = draw["coverage"]
    print(f"{len(sample)} of {args.sample} episodes drawn from {name} at {revision} (seed {args.seed}): walked "
          f"{len(draw['walk'])}, {results['no labels']} with no labels, {results['refused']} refused")
    if len(sample) < args.sample:
        print(f"  only {len(sample)} labelled episodes could be drawn")
    print(f"  coverage: {cov['unlabelled']} of {cov['episodes']} episodes in {len(cov['data_files'])} data files have "
          "no subtask labels")
    for step in draw["walk"]:
        if step["result"] == "refused":
            print(f"  refused episode {step['episode']}: {step['reason']}")
    if shown:
        print(f"  {shown} labels could not be shown (listed in imports/*.skipped.json)")
    if kept:
        print(f"  {kept} episodes already have a saved review; their predictions/ file was left as it was")
    return 0


def robocheck_commit() -> str:
    """The commit the audit ran from, for its page, flagged when tracked files have changes."""
    git = ["git", "-C", str(ROOT)]
    try:
        head = subprocess.run([*git, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True)
        dirty = subprocess.run([*git, "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True,
                               check=True)
    except (OSError, subprocess.CalledProcessError):
        return "unknown (not a git checkout)"
    return f"{head.stdout.strip()} with local changes" if dirty.stdout.strip() else head.stdout.strip()


def cmd_audit(args) -> int:
    """Write the audit page of a dataset's drawn and reviewed episodes (audits/<owner>__<name>.md by default) and its
    reviewed labels beside it (<page>.labels.parquet, the sidecar)."""
    from . import audit, lerobot

    try:
        result = audit.read(args.root, args.dataset)
    except audit.Refused as err:
        sys.exit(f"audit refused: {err}")
    figs = audit.figures(result["episodes"])
    out = args.out or args.root / "audits" / f"{audit.file_name(args.dataset)}.md"
    commit = robocheck_commit()
    write_atomic(out, audit.page(result, figs, commit, args.spot_checked, args.disagreements))
    sidecar = out.with_suffix(".labels.parquet")
    lerobot.write_sidecar(audit.sidecar_rows(result["episodes"]), sidecar,
                          {"dataset": args.dataset, "revision": result["draw"]["revision"], "commit": commit})
    anyone, f1, name = figs["errors"]["any"], figs["f1"], figs["name_accuracy"]
    print(f"{args.dataset}: {figs['n']} episodes audited, {len(result['unusable'])} unusable -> "
          f"{os.path.relpath(out, Path.cwd())}")
    print(f"  reviewed labels -> {os.path.relpath(sidecar, Path.cwd())}")
    f1_text = "none" if f1["value"] is None else f"{f1['value']:.1f}"
    name_text = "none" if name["value"] is None else f"{name['value']:.0f}%"
    print(f"  episodes with an error: {anyone['episodes']} of {figs['n']}; boundary F1@50 {f1_text}; "
          f"name accuracy {name_text}")
    lows = [f"{label} {fmt(f['ci'][0])}" for label, f, fmt in [("F1@50", f1, lambda x: f"{x:.1f}"),
                                                                ("name accuracy", name, lambda x: f"{x:.0f}%")]
            if f["ci"]]
    lows_text = f" ({', '.join(lows)})" if lows else ""
    print(f"  quality bar (lower ends: boundary F1@50 >= {audit.F1_BAR:g}, name accuracy >= {audit.NAME_BAR:g}%): "
          f"{'met' if audit.meets_bar(figs) else 'not met'}{lows_text}")
    return 0


def cmd_apply_labels(args) -> int:
    """Write a sidecar's reviewed labels into a new folder in the dataset's own layout (eng D13)."""
    from . import lerobot

    try:
        done = lerobot.apply_labels(args.dataset_dir, args.sidecar, args.out)
    except (ValueError, OSError) as err:
        sys.exit(f"apply-labels FAILED: {err}\n{args.out} was not made and {args.dataset_dir} is unchanged")
    print(f"{done['episodes']} episodes' labels written into {done['files']} data files in {args.out}; everything "
          f"else links to {args.dataset_dir}")
    print(f"  checked: every other column and row, episode lengths and links. LeRobot's loader: {done['loader']}")
    return 0


def timing_problem(root: Path, doc) -> str | None:
    """Why a saved review can't be used with its episode record, ending with the fix, or None. An episode with no
    record can't be compared (reviews copied without their records), so its review is used as saved."""
    try:
        record = library.read_record(root, doc.video.video_id)
    except ValueError as err:
        return str(err)
    if record is None:
        return None
    mismatch = reviews.timing_mismatch(doc, {"num_frames": record.num_frames, "fps": record.fps})
    if mismatch is None:
        return None
    return f"{mismatch}; run make frames to check the episode and fix whichever file is wrong"


def export_task(args) -> int:
    """export OWNER/NAME --task: the task's finished reviews as one label file for apply-labels."""
    from . import lerobot, overview

    if len(args.video_ids) != 1:
        sys.exit("export --task takes one dataset, as OWNER/NAME")
    task = find_task(args.root, args.video_ids[0], args.task, args.camera)
    rows, refused = overview.reviewed_labels(args.root, task)
    for line in refused:
        print(f"  left out, {line}")
    if not rows:
        sys.exit("export FAILED: no finished review of this task can be written back")
    out = args.root / "exports" / f"{task.key}.labels.parquet"
    lerobot.write_sidecar(rows, out, {"dataset": task.dataset, "revision": task.revision or "unknown",
                                      "commit": robocheck_commit()})
    print(f"{len({r['episode_index'] for r in rows})} episodes, {len(rows)} subtasks -> {os.path.relpath(out, Path.cwd())}")
    print("next: make apply-labels, with the downloaded dataset, this file and --out NEW_FOLDER")
    return 0


def cmd_export(args) -> int:
    if args.task is not None:
        return export_task(args)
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
        problem = timing_problem(args.root, doc)
        if problem:
            print(f"{path.name}: FAILED, {problem}")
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


def find_task(root: Path, dataset: str, task: str, camera: str | None):
    """The imported task a command names; exits listing the imported ones when there is none, or more than one camera."""
    from . import tasks

    known = list(tasks.load_all(root).values())
    found = [t for t in known if (t.dataset, t.task) == (dataset, task) and camera in (None, t.camera)]
    if len(found) == 1:
        return found[0]
    lines = "\n".join(f"  {t.dataset} --task {t.task!r} --camera {t.camera}" for t in found or known)
    sys.exit(f"{'more than one camera: add --camera' if found else f'{task!r} of {dataset} is not imported here'}\n"
             + (f"imported:\n{lines}" if lines else "import a task first (make import-labels)"))


def cmd_update(args) -> int:
    """The app's Update model button, in the terminal."""
    from . import learn

    task = find_task(args.root, args.dataset, args.task, args.camera)
    lock = learn.take_lock(args.root)
    if lock is None:
        sys.exit("update refused: a run is already on (the app's Overview shows it)")
    with lock:
        return learn.main(args.root, task.key)


def cmd_save_key(args) -> int:
    """Save the key of an AI service, typed without being shown."""
    address = args.server or llm.Model().address
    key = getpass.getpass(f"Key for {address}: ").strip()
    if not key:
        sys.exit("save-key FAILED: no key given")
    if args.server:
        llm.save_key(address, key)
    else:
        try:
            llm.save_claude_key(key)
        except llm.CantAsk as err:
            sys.exit(f"save-key FAILED: {err}")
    print(f"saved for {address} in {llm.keys_file()}, readable by you only")
    return 0


def cmd_from_videos(args) -> int:
    """A folder of videos as an unlabelled LeRobot dataset in downloads/, and its episodes ready to label."""
    from . import from_videos, lerobot, tasks

    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.dataset) or {".", ".."} & set(args.dataset.split("/")):
        sys.exit(f"from-videos FAILED: name the new dataset like me/cups, not {args.dataset!r}")
    out = args.root / "downloads" / args.dataset
    try:
        n = from_videos.make_dataset(args.folder, args.task, out)
        found, problems, _ = lerobot.records(args.root, out, from_videos.CAMERA)
    except (ValueError, OSError, subprocess.CalledProcessError) as err:
        sys.exit(f"from-videos FAILED: {err}")
    if problems:
        sys.exit("from-videos FAILED: " + "; ".join(problems))
    for vid, record in found.items():
        write_atomic(args.root / library.EPISODES / f"{vid}.json", record.model_dump_json(indent=1, exclude_none=True))
    tasks.add(args.root, args.dataset, args.task, from_videos.CAMERA, {r.episode_index: v for v, r in found.items()})
    print(f"{n} videos linked as {args.dataset}; next: make label ARGS=\"{args.dataset} --task '{args.task}'\"")
    return 0


def cmd_label(args) -> int:
    """Draft labels with an AI model that follows the task's guide, after saying what is sent where and asking."""
    from . import label, learn

    task = find_task(args.root, args.dataset, args.task, args.camera)
    path = label.guide_path(args.root, task.key)
    if not path.exists():
        write_atomic(path, label.template(task.task))
        print(f"Wrote an empty labelling guide. Fill it in, then run this again:\n  {os.path.relpath(path, Path.cwd())}")
        return 0
    model = llm.Model(args.model, args.server)
    try:
        guide = label.read_guide(args.root, task.key)
        episodes = label.choose(args.root, task, args.episodes, args.rest)
        records = [r for e in episodes if (r := library.read_record(args.root, e.video_id))]
        tokens = label.picture_tokens(args.root, records)
    except (ValueError, OSError, subprocess.CalledProcessError) as err:
        sys.exit(f"label FAILED: {err}")
    if not episodes:
        print("Nothing to draft: every episode has a review or a draft. Name some with --episodes to draft them again.")
        return 0
    minutes, price = sum(r.num_frames / r.fps for r in records) / 60, llm.cost(model.name, tokens, 0)
    print(f"{len(episodes)} episodes, {minutes:.1f} minutes of video, with {model.name} at {model.address}")
    print("  The server is on this computer: nothing is uploaded." if model.local else
          f"  This uploads still frames of these episodes and your guide to {model.address}.")
    if price is not None:
        print(f"  The pictures cost about ${price:.2f} at list price; the model's thinking and answers add to that.")
    if not args.yes and input("Go ahead? [y/N] ").strip().lower() != "y":
        print("Nothing was sent.")
        return 0
    lock = learn.take_lock(args.root)
    if lock is None:
        sys.exit("label refused: a run is already on; wait for it, or stop it in the app")
    with lock:
        try:
            done = label.run(args.root, task, episodes, guide, model)
        except llm.CantAsk as err:
            sys.exit(f"label STOPPED: {err}\nDrafts written so far are kept.")
        except KeyboardInterrupt:
            sys.exit("\nlabel stopped. Drafts written so far are kept.")
    used = done["drafted"].values()
    spent = label.spent(done)
    print(f"{len(used)} drafted, {len(done['failed'])} failed (AI draft {done['number']}); "
          f"{sum(u['tokens_in'] for u in used):,} tokens in, {sum(u['tokens_out'] for u in used):,} out"
          + (f", ${spent:.2f} at list price" if spent is not None else ""))
    print("next: make review")
    return 1 if done["failed"] else 0


def cmd_use_model(args) -> int:
    """Add a shared model file and draft with it."""
    from . import learn

    if missing := learn.missing_packages():
        sys.exit(f"use-model FAILED: {', '.join(missing)} not installed; run {learn.INSTALL}")
    lock = learn.take_lock(args.root)
    if lock is None:
        sys.exit("use-model refused: a run is on; wait for it, or stop it in the app")
    with lock:
        try:
            key, number = learn.add_shared(args.root, args.file)
        except (learn.Refused, OSError, ValueError) as err:
            sys.exit(f"use-model FAILED: {err}")
        print(f"added as Model {number}, now in use; writing drafts")
        return learn.main(args.root, key, drafts_only=True)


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
        problem = timing_problem(args.root, doc)
        if problem:
            sys.exit(f"{problem}, then train again")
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
        feats = {v: features.load_or_extract(args.root, v) for v, _, _ in labelled}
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
        sys.exit(f"no model at {os.path.relpath(model_path, ROOT)}; run make train first")
    from . import features, head  # torch

    model, meta = head.load(model_path)
    print(f"model: {os.path.relpath(model_path, ROOT)}")
    taxonomy = Taxonomy.model_validate(meta["taxonomy"])
    out_dir = args.root / "predictions"
    video_ids = args.video_ids or [v for v in library.video_ids(args.root) if fnmatch(v, taxonomy.videos)]
    failed = 0
    for video_id in video_ids:
        try:
            record = library.read_record(args.root, video_id)
            reason = (f"no episode record {library.EPISODES}/{video_id}.json" if record is None
                      else prelabel_blocker(args.root, video_id))
        except ValueError as err:
            reason = str(err)
        if reason:
            print(f"{video_id}: skipped, {reason}")
            failed += bool(args.video_ids)  # a video asked for by name is never skipped quietly
            continue
        try:
            feats = features.load_or_extract(args.root, video_id)
        except (ValueError, FileNotFoundError, subprocess.CalledProcessError) as err:
            print(f"{video_id}: FAILED: {err}")
            failed += 1
            continue
        probs = head.predict(model, feats)
        version = (f"{meta['encoder']} features, TCN head trained {meta['trained_at'][:10]} on "
                   f"{meta['steps']} reviewed steps of {', '.join(meta['trained_on'])}")
        pred = segmenter.prediction(video_id, segmenter.decode(probs, meta["priors"]), probs, taxonomy,
                                    record.num_frames, version)
        name = f"{video_id}.{segmenter.MODEL}.json"
        doc = reviews.from_prediction(pred, record.num_frames, record.fps, name)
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
        replaced = reviews.covered(doc)
        unusable = [x for x in doc.segments if x.level == "episode" and x.review.status == "rejected"
                    and x.id not in replaced]  # never scored, nor are the steps inside them
        if not known.any():
            print("  nothing approved yet; not scored")
        else:
            s = segmenter.scores(predicted, truth)
            print(f"  MoF {s['MoF']:5.1f}  Edit {s['Edit']:5.1f}  F1@10/25/50 {s['F1@10']:5.1f} {s['F1@25']:5.1f} "
                  f"{s['F1@50']:5.1f}  ({int(known.sum())} steps)")
            pending = sum(1 for x in live(doc.segments) if x.level in ("subtask", "other") and x.review.status == "pending"
                          and not any(reviews.contains(e, x) for e in unusable))
            if pending:
                print(f"  partial: scored {int(known.sum())} of {len(truth)} steps; {pending} subtasks pending")
            print("  recall by step:")
            for c, name in enumerate(segmenter.classes(taxonomy)):
                n = int((known & (truth == c)).sum())
                recall = f"{100 * float((predicted[known & (truth == c)] == c).mean()):5.1f}" if n else "    -"
                print(f"    {recall}  {name}  ({n} steps)")
        if unmapped:
            print(f"  not scored: {len(unmapped)} approved subtasks with text not on the list")
        unfixed = sum(1 for x in doc.segments if x.level in ("subtask", "other") and x.review.status == "rejected"
                      and x.id not in replaced)  # a model's step nothing replaced: skipped, like a pending one
        if unfixed:
            print(f"  not scored: {unfixed} rejected subtasks not fixed or deleted yet")
        if unusable:
            print(f"  not scored: {len(unusable)} rejected (unusable) episodes")
        if unlisted:
            print(f"  {len(unlisted)} predicted subtasks with text not on the list, scored as wrong")
    c = reviews.changes(doc, label)
    if c["predicted"]:
        shift = f", median {c['shift_s']:.1f} s" if c["shift_s"] is not None else ""
        print(f"  changes to the {c['predicted']} predicted subtasks"
              f"{f' of {made_from.file}' if made_from else ''}: approved as predicted {c['as_predicted']}, "
              f"edited {c['edited']} (edges moved {c['edges_moved']}{shift}; renamed {c['renamed']}; "
              f"rerated {c['rerated']}), "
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
        sys.exit(f"no reviews in {shown}; review and save a video first")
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
    parser = argparse.ArgumentParser(prog="robocheck")
    sub = parser.add_subparsers(dest="command", required=True)
    data_root = argparse.ArgumentParser(add_help=False)
    data_root.add_argument("--root", type=lambda p: Path(p).resolve(), default=ROOT,
                      help="data folder holding episodes/, predictions/ and reviews/ (default: the repo)")
    r = sub.add_parser("review", parents=[data_root], help="run the review app on 127.0.0.1")
    r.add_argument("--port", type=int, default=8000)
    r.set_defaults(func=cmd_review)
    u = sub.add_parser("add-user", help="add a reviewer account")
    u.add_argument("username")
    u.set_defaults(func=cmd_add_user)
    i = sub.add_parser("import-lerobot", parents=[data_root],
                       help="write an episode record for each downloaded episode of a LeRobot v3 dataset")
    i.add_argument("dataset", type=lambda p: Path(os.path.abspath(p)), help="the dataset folder, inside the data folder")
    i.add_argument("--camera", required=True, help="the video key to review, such as observation.images.top")
    i.add_argument("--episodes", nargs="*", type=int, help="episode indexes (default: every downloaded episode)")
    i.set_defaults(func=cmd_import)
    il = sub.add_parser("import-labels", parents=[data_root],
                        help="draw a seeded sample of a LeRobot dataset's labelled episodes and set them up for review")
    il.add_argument("dataset", help="a Hub dataset id (owner/name; downloaded into downloads/) or a downloaded folder")
    il.add_argument("--camera", required=True, help="the video key to review, such as observation.images.head")
    il.add_argument("--task", help="import episodes of this task only, for the learning loop")
    il.add_argument("--episodes", type=int, nargs="+", help="with --task: exactly these episode numbers")
    il.add_argument("--unlabelled", type=int, default=0, metavar="N",
                    help="with --task: also draw N episodes that have no labels, for the model to draft")
    il.add_argument("--labels-by", choices=["people", "machine"],
                    help="with --task: who wrote the dataset's labels (default machine); run again to change it")
    il.add_argument("--sample", type=int, help="episodes to draw (default 16 with --task, else 30)")
    il.add_argument("--seed", type=int, default=0, help="the draw's seed, published with the audit (default 0)")
    il.add_argument("--revision", help="Hub branch, tag or commit; the commit is recorded (default: the task's earlier "
                                       "import, else main)")
    il.set_defaults(func=cmd_import_labels)
    a = sub.add_parser("audit", parents=[data_root],
                       help="write the audit page of a dataset's reviewed sample (after import-labels and review)")
    a.add_argument("dataset", help="the dataset id given to import-labels, owner/name")
    a.add_argument("--spot-checked", type=int, required=True, help="episodes the independent spot check looked at")
    a.add_argument("--disagreements", type=int, required=True, help="disagreements the spot check found")
    a.add_argument("--out", type=lambda p: Path(p).resolve(), help="default: audits/<owner>__<name>.md in the data folder")
    a.set_defaults(func=cmd_audit)
    al = sub.add_parser("apply-labels", help="write reviewed labels into a new folder in the dataset's own layout")
    al.add_argument("dataset_dir", type=Path, help="the downloaded dataset folder, such as downloads/owner/name")
    al.add_argument("sidecar", type=Path, help="the label file export --task or audit wrote (.labels.parquet)")
    al.add_argument("--out", type=Path, required=True, help="a new or empty folder; videos and meta are linked, not copied")
    al.set_defaults(func=cmd_apply_labels)
    f = sub.add_parser("frames", parents=[data_root], help="check each episode record against its video file again")
    f.add_argument("video_ids", nargs="*", help="default: every episodes/*.json in the data folder")
    f.set_defaults(func=cmd_frames)
    e = sub.add_parser("export", parents=[data_root], help="write approved subtasks under approved episodes as JSONL")
    e.add_argument("video_ids", nargs="*", help="default: every reviews/*.json in the data folder")
    e.add_argument("--task", help="with OWNER/NAME: write this task's finished reviews as a label file for apply-labels")
    e.add_argument("--camera", help="needed when the task was imported from more than one camera")
    e.add_argument("--verbose", action="store_true", help="list the ids of skipped subtasks")
    e.set_defaults(func=cmd_export)
    up = sub.add_parser("update", parents=[data_root], help="learn from a task's finished reviews (the Update model button)")
    up.add_argument("dataset", metavar="OWNER/NAME")
    up.add_argument("--task", required=True, help="the task, as the dataset names it")
    up.add_argument("--camera", help="needed when the task was imported from more than one camera")
    up.set_defaults(func=cmd_update)
    fv = sub.add_parser("from-videos", parents=[data_root],
                        help="set a folder of .mp4 files up as an unlabelled LeRobot dataset, one episode per file")
    fv.add_argument("folder", type=Path)
    fv.add_argument("dataset", metavar="OWNER/NAME", help="a name for the new dataset; it is made in downloads/")
    fv.add_argument("--task", required=True, help="what the videos show, in a few words")
    fv.set_defaults(func=cmd_from_videos)
    lb = sub.add_parser("label", parents=[data_root],
                        help="draft labels for a task with an AI model that follows your guide (a first few episodes)")
    lb.add_argument("dataset", metavar="OWNER/NAME")
    lb.add_argument("--task", required=True, help="the task, as the dataset names it")
    lb.add_argument("--camera", help="needed when the task was imported from more than one camera")
    which = lb.add_mutually_exclusive_group()
    which.add_argument("--episodes", type=int, nargs="+", help="exactly these episode numbers")
    which.add_argument("--rest", action="store_true", help="every episode with no review and no AI draft yet")
    lb.add_argument("--model", default=llm.CLAUDE, help="the model's name (default: %(default)s)")
    lb.add_argument("--server", help="an OpenAI-compatible server's address, such as http://localhost:11434/v1 "
                                     "(default: Claude)")
    lb.add_argument("--yes", action="store_true", help="send without asking")
    lb.set_defaults(func=cmd_label)
    sk = sub.add_parser("save-key", help="save the key of an AI service for label, outside the repo")
    sk.add_argument("--server", help="the server the key is for (default: Claude)")
    sk.set_defaults(func=cmd_save_key)
    um = sub.add_parser("use-model", parents=[data_root], help="add a shared model file for an imported task and draft with it")
    um.add_argument("file", type=Path)
    um.set_defaults(func=cmd_use_model)
    t = sub.add_parser("train", parents=[data_root], help="learn the prelabeling model from approved subtasks")
    t.add_argument("--taxonomy", type=lambda p: Path(p).resolve(), required=True,
                   help="the label list, a taxonomy JSON file (docs/data-formats.md)")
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
    rp.add_argument("--taxonomy", type=lambda p: Path(p).resolve(), required=True,
                    help="the label list, a taxonomy JSON file (docs/data-formats.md)")
    rp.set_defaults(func=cmd_report)
    args = parser.parse_args()
    if args.command == "report" and args.prediction and len(args.video_ids) != 1:
        rp.error("--prediction scores one review: name exactly one VIDEO_ID")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
