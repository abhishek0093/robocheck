"""The audit page: how often a dataset's own subtask labels were wrong, measured on the sample import-labels drew.

It reads the data folder: imports/<owner>__<name>.sample.json (the draw) and, for each drawn episode, its labels as
the dataset gives them (imports/<video_id>.dataset.json), the labels the import could not show (.skipped.json), its
record (episodes/) and its review (reviews/). Error types come from each review record (reviews.errors, Dec 17 R1);
every figure has an episode-level bootstrap interval (Dec 17 R5). numpy only, no torch.
"""
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from . import lerobot, library, reviews, segmenter
from .models import PredictionFile, ReviewFile, live

# The label mistakes the audit counts, in page order (Dec 17 rubric). Out of order is only ever set by the reviewer.
ERRORS = {"wrong_name": "Wrong name", "invented": "Invented step", "missed": "Missed step",
          "boundary": f"Boundary (an edge off by more than {reviews.BOUNDARY_S:g} s)", "out_of_order": "Out of order",
          "malformed": "Malformed span (from import)"}
F1_BAR, NAME_BAR = 85.0, 90.0  # the quality bar, read at the lower end of each interval (Dec 17 R5)
RESAMPLES = 2000


class Refused(Exception):
    """The sample can't be audited yet; the message names every episode and step in the way."""


def file_name(dataset: str) -> str:
    return dataset.replace("/", "__")


def md(text) -> str:
    """Third-party text made safe for one markdown table cell: one line, markdown characters escaped."""
    text = " ".join(str(text).split())
    for ch in "\\`*_[]<>|":
        text = text.replace(ch, "\\" + ch)
    return text


def unusable(doc: ReviewFile) -> bool:
    """The reviewer rejected the episode itself (R15/D3): it is left out of every figure."""
    replaced = reviews.covered(doc)
    return any(s.level == "episode" and s.review.status == "rejected" and s.id not in replaced for s in doc.segments)


def blockers(doc: ReviewFile) -> list[str]:
    """Why a review can't be audited yet: each pending subtask, and each rejected dataset subtask with nothing in its
    place (its type is unknown until it is replaced, deleted or approved)."""
    kinds = reviews.derived_errors(doc)
    out = []
    for s in sorted((s for s in doc.segments if s.level == "subtask"), key=lambda s: s.start_frame):
        where = f'subtask "{s.text}" (f{s.start_frame}-f{s.end_frame})'
        if s.review.status == "pending":
            out.append(f"{where} is pending")
        elif reviews.UNRESOLVED in kinds.get(s.id, []):
            out.append(f"{where} is rejected with nothing in its place: draw the right step over it, delete it, or "
                       "approve it")
    return out


def episode_figures(doc: ReviewFile, given: PredictionFile, skipped: list[dict]) -> dict:
    """One audited episode's counts: subtasks per error type, granularity, names kept, time matches and the size of
    each boundary error. given: the episode's labels as the dataset gives them; skipped: those the import couldn't
    show, each a malformed span."""
    kinds = reviews.errors(doc)
    targets = reviews.compared_with(doc)
    subs = [s for s in doc.segments if s.level == "subtask"]
    predicted = sorted((s for s in subs if s.review.original), key=lambda s: s.review.original.start_frame)
    truth = sorted((s for s in live(subs) if not s.idle), key=lambda s: s.start_frame)
    dataset_subs = [s for s in given.segments if s.level == "subtask"]
    types, positions, shifts = Counter(), Counter(), []

    def position(i: int, n: int) -> str:
        return "first" if i == 0 else "last" if i == n - 1 else "middle"

    for i, s in enumerate(predicted):
        k = kinds.get(s.id, [])
        types.update(k)
        if any(x in ERRORS for x in k):
            positions[position(i, len(predicted))] += 1
        if "boundary" in k and s.id in targets:
            shifts += [d for d in reviews.edge_shifts(s, targets[s.id], doc.video.fps) if d > reviews.BOUNDARY_S]
    for i, s in enumerate(truth):
        k = kinds.get(s.id, [])
        if s.review.original is None and any(x in ERRORS for x in k):
            types.update(k)
            positions[position(i, len(truth))] += 1
    types["malformed"] = len(skipped)
    named = [s for s in predicted if reviews.GRANULARITY not in kinds.get(s.id, [])]
    spans = lambda segs: [(0, s.start_frame, s.end_frame) for s in segs]  # one class: matched by time alone
    return {"types": {k: types[k] for k in ERRORS}, "granularity": types[reviews.GRANULARITY],
            "named": len(named), "misnamed": sum(bool({"wrong_name", "invented"} & set(kinds.get(s.id, [])))
                                                 for s in named),
            "dataset_subtasks": len(dataset_subs), "reviewed_subtasks": len(truth),
            "matched": segmenter.hits(spans(dataset_subs), spans(truth), 0.5),
            "boundary_s": shifts, "positions": dict(positions)}


def read(root: Path, dataset: str) -> dict:
    """The draw and each drawn episode's figures; Refused, naming every problem, unless every review is finished."""
    sample_path = root / "imports" / f"{file_name(dataset)}.sample.json"
    if not sample_path.exists():
        raise Refused(f"imports/{sample_path.name} not found; run make import-labels for {dataset} first")
    draw = json.loads(sample_path.read_text())
    episodes, left_out, problems = [], [], []
    for vid in draw["sampled"]:
        given_path = root / "imports" / f"{vid}.{lerobot.SOURCE}.json"
        review_path = root / "reviews" / f"{vid}.json"
        if not given_path.exists():
            problems.append(f"{vid}: imports/{given_path.name} not found; run make import-labels again")
            continue
        if not review_path.exists():
            problems.append(f"{vid}: not reviewed yet")
            continue
        try:
            record = library.read_record(root, vid)  # its ValueError names the file
            doc = reviews.load(review_path)
        except reviews.LoadError as err:
            problems.append(f"{vid}: reviews/{vid}.json can't be read: {err}")
            continue
        except ValueError as err:
            problems.append(f"{vid}: {err}")
            continue
        try:
            given = reviews.read_model(given_path, PredictionFile)
        except reviews.LoadError as err:
            problems.append(f"{vid}: imports/{given_path.name} can't be read: {err}")
            continue
        made_from = doc.prediction_set.file if doc.prediction_set else None
        if made_from != given_path.name:
            problems.append(f"{vid}: reviews/{vid}.json was made from {made_from or 'no prediction file'}, not the "
                            f"dataset's labels ({given_path.name})")
            continue
        index = record.episode_index if record else None
        if unusable(doc):
            left_out.append(index if index is not None else vid)
            continue
        why = blockers(doc)
        if why:
            problems += [f"{vid}: {w}" for w in why]
            continue
        skipped_path = root / "imports" / f"{vid}.{lerobot.SOURCE}.skipped.json"
        skipped = json.loads(skipped_path.read_text()) if skipped_path.exists() else []
        episodes.append({"video_id": vid, "episode": index if index is not None else vid,
                         "task": record.task if record else None, "saved_by": doc.saved_by, "saved_at": doc.saved_at,
                         "doc": doc, **episode_figures(doc, given, skipped)})
    if problems:
        raise Refused(f"{len(problems)} problems; the audit counts finished reviews only:\n" +
                      "\n".join(f"  {p}" for p in problems))
    if not episodes:
        raise Refused("nothing to audit: every drawn episode is unusable" if left_out else "the draw has no episodes")
    return {"draw": draw, "episodes": episodes, "unusable": left_out}


def sidecar_rows(episodes: list[dict]) -> list[dict]:
    """The reviewed labels of the audited episodes, one row per subtask in time order, idle spans left out (D9).
    Frames are the episode's own 0-based frame_index, half-open (C12). source: "dataset" for a dataset label approved as
    it was, else "human-reviewed". error_type: what the review found wrong with the dataset label(s) the row stands
    for, as on the audit page (a reviewer-added step: missed; a split or merged piece: granularity). Deleted dataset
    labels have no row; the audit page counts them."""
    rows = []
    for e in episodes:
        doc = e["doc"]
        kinds, by_id, stands_for = reviews.errors(doc), {s.id: s for s in doc.segments}, defaultdict(list)
        for pid, target in reviews.compared_with(doc).items():
            if target.id != pid:
                stands_for[target.id].append(pid)  # a rejected dataset label this reviewer-drawn step replaced

        def types(s) -> list[str]:
            out, seen, todo = [], set(), [s.id]
            while todo:
                i = todo.pop(0)
                if i not in seen:
                    seen.add(i)
                    out += [k for k in kinds.get(i, []) if k not in out]
                    todo += stands_for[i] + by_id[i].review.derived_from
            return out

        for s in sorted((s for s in live(doc.segments) if s.level == "subtask" and not s.idle),
                        key=lambda s: s.start_frame):
            rows.append({"episode_index": e["episode"], "start_frame": s.start_frame, "end_frame": s.end_frame,
                         "text": s.text,
                         "source": "dataset" if s.review.original and not reviews.is_edited(s) else "human-reviewed",
                         "error_type": types(s)})
    return rows


def figures(episodes: list[dict], resamples: int = RESAMPLES, seed: int = 0) -> dict:
    """Every audit figure as a point value with its 95% interval, from an episode-level bootstrap (Dec 17 R5)."""
    n, every = len(episodes), np.arange(len(episodes))

    def with_interval(stat) -> dict:
        return {"value": stat(every), "ci": segmenter.bootstrap(stat, n, resamples, seed)}

    def share(has: np.ndarray) -> dict:
        return {"episodes": int(has.sum()), **with_interval(lambda i: float(has[i].mean()))}

    def ratio(num: np.ndarray, den: np.ndarray):
        return lambda i: None if den[i].sum() == 0 else float(100 * num[i].sum() / den[i].sum())

    col = lambda key: np.array([e[key] for e in episodes], dtype=float)
    out = {"n": n, "errors": {}}
    any_error = np.array([any(e["types"].values()) for e in episodes])
    out["errors"]["any"] = {**share(any_error), "subtasks": sum(sum(e["types"].values()) for e in episodes)}
    for k in ERRORS:
        out["errors"][k] = {**share(np.array([e["types"][k] > 0 for e in episodes])),
                            "subtasks": sum(e["types"][k] for e in episodes)}
    named = col("named")
    out["name_accuracy"] = {**with_interval(ratio(named - col("misnamed"), named)), "over": int(named.sum())}
    sizes = col("dataset_subtasks") + col("reviewed_subtasks")
    out["f1"] = {**with_interval(ratio(2 * col("matched"), sizes)),
                 "dataset": int(col("dataset_subtasks").sum()), "reviewed": int(col("reviewed_subtasks").sum())}
    shifts = [e["boundary_s"] for e in episodes]

    def median(i):
        pooled = [x for j in i for x in shifts[j]]
        return float(statistics.median(pooled)) if pooled else None

    out["median_boundary_s"] = {**with_interval(median), "edges": sum(map(len, shifts))}
    out["granularity"] = {"subtasks": sum(e["granularity"] for e in episodes),
                          "episodes": sum(e["granularity"] > 0 for e in episodes)}
    out["positions"] = dict(sum((Counter(e["positions"]) for e in episodes), Counter()))
    return out


def meets_bar(figs: dict) -> bool:
    """True only if the lower end of both intervals clears the bar (boundary F1@50 85, name accuracy 90%): a
    straddling interval does not (Dec 17 R5)."""
    f1, name = figs["f1"]["ci"], figs["name_accuracy"]["ci"]
    return f1 is not None and name is not None and f1[0] >= F1_BAR and name[0] >= NAME_BAR


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def page(result: dict, figs: dict, commit: str, spot_checked: int, disagreements: int) -> str:
    """The audit page in markdown: every number with its n and interval, the exclusions and the method."""
    draw, episodes, n = result["draw"], result["episodes"], figs["n"]
    dataset, revision, seed = draw["dataset"], draw["revision"], draw["seed"]
    pct = lambda x: f"{100 * x:.0f}%"
    reviewers = sorted({e["saved_by"] for e in episodes if e["saved_by"]})
    dates = sorted(e["saved_at"][:10] for e in episodes if e["saved_at"])
    source = (f"{dataset}, a local copy (no Hub revision)" if revision == "local" else
              f"[{dataset}](https://huggingface.co/datasets/{dataset}) at revision `{revision[:12]}`")
    who = "one reviewer" if len(reviewers) <= 1 else f"{len(reviewers)} reviewers"
    lines = [f"# Subtask label audit: {dataset}", "",
             f"- Dataset: {source}",
             f"- Labels checked: the `{draw['layout']}` rows whose style is `subtask` (LeRobot "
             f"{draw.get('codebase_version') or 'version not given'}), seen through camera `{draw['camera']}`",
             f"- Sample: {len(draw['sampled'])} episodes drawn with seed {seed} from the episodes with subtask labels; "
             f"{n} audited, {len(result['unusable'])} unusable (see [Exclusions](#exclusions))",
             f"- Reviewed by {', '.join(reviewers) or 'unknown'}"
             f"{f' from {dates[0]} to {dates[-1]}' if dates else ''}; robocheck commit `{commit}`", "",
             f"Error rates from {who} correcting VLM drafts, likely a lower bound; an independent spot check of "
             f"{plural(spot_checked, 'episode')} found {plural(disagreements, 'disagreement')}.", "",
             "## Errors", "",
             f"Share of the {n} audited episodes with at least one error of each type, with 95% intervals.", "",
             "| Error type | Episodes | Share (95% interval) | Subtasks |", "|---|---|---|---|"]
    for key, name in [("any", "Any error"), *ERRORS.items()]:
        e = figs["errors"][key]
        lo, hi = e["ci"]
        lines.append(f"| {name} | {e['episodes']} of {n} | {pct(e['value'])} ({pct(lo)}-{pct(hi)}) | {e['subtasks']} |")
    g = figs["granularity"]
    lines += ["", f"Not counted as errors: granularity, a step split or merged where the steps were otherwise right "
              f"({plural(g['subtasks'], 'subtask')} in {plural(g['episodes'], 'episode')}). Same-meaning wording was "
              "approved as written; any rename counts as a wrong name, and rewordings are not counted.", "",
              "| Figure | Value (95% interval) | Over |", "|---|---|---|"]

    def value(f: dict, fmt) -> str:
        if f["value"] is None:
            return "none"
        return f"{fmt(f['value'])} ({fmt(f['ci'][0])}-{fmt(f['ci'][1])})"

    na, f1, mb = figs["name_accuracy"], figs["f1"], figs["median_boundary_s"]
    lines += [f"| Name accuracy | {value(na, lambda x: f'{x:.0f}%')} | {na['over']} dataset subtasks (split or merged "
              "ones left out) |",
              f"| Boundary F1@50, names ignored | {value(f1, lambda x: f'{x:.1f}')} | {f1['dataset']} dataset and "
              f"{f1['reviewed']} reviewed subtasks |",
              f"| Median boundary error | {value(mb, lambda x: f'{x:.1f} s')} | {plural(mb['edges'], 'edge')} off by more "
              f"than {reviews.BOUNDARY_S:g} s |", ""]
    totals = {k: figs["errors"][k]["subtasks"] for k in ERRORS}
    if sum(totals.values()):
        most = max(totals.values())
        tops = [ERRORS[k].split(" (")[0].lower() for k in ERRORS if totals[k] == most]  # every type tied for most
        named = tops[0] if len(tops) == 1 else f"{', '.join(tops[:-1])} and {tops[-1]}"
        count = f"{most}" if len(tops) == 1 else f"{most} each"
        pos = figs["positions"]
        lines.append(f"Most common error{'' if len(tops) == 1 else 's'}: {named} ({count}, of "
                     f"{figs['errors']['any']['subtasks']}). Where the errors fall in an episode (malformed spans left "
                     f"out): first step {pos.get('first', 0)}, middle steps {pos.get('middle', 0)}, last step "
                     f"{pos.get('last', 0)}; in an episode with one step, it counts as first.")
    else:
        lines.append("No errors found in this sample.")
    lines += ["", "## Episodes", "",
              "| Episode | Task | Dataset subtasks | Reviewed subtasks | Errors | F1@50 |", "|---|---|---|---|---|---|"]
    for e in sorted(episodes, key=lambda e: str(e["episode"]).zfill(12)):
        errs = ", ".join(f"{ERRORS[k].split(' (')[0].lower()} {c}" for k, c in e["types"].items() if c) or "none"
        size = e["dataset_subtasks"] + e["reviewed_subtasks"]
        ep_f1 = f"{100 * 2 * e['matched'] / size:.1f}" if size else "-"
        lines.append(f"| <a id=\"episode-{md(e['episode'])}\"></a>{md(e['episode'])} | {md(e['task'] or '')} | "
                     f"{e['dataset_subtasks']} | {e['reviewed_subtasks']} | {errs} | {ep_f1} |")
    cov, walk = draw["coverage"], draw["walk"]
    refused = [w for w in walk if w["result"] == "refused"]
    lines += ["", "## Exclusions", "",
              f"- Coverage: {cov['unlabelled']} of {cov['episodes']} episodes in the "
              f"{plural(len(cov['data_files']), 'data file')} read have no subtask labels; episodes without labels "
              "are not drawn.",
              "- Refused by the import (the next episode in the draw took each place): " +
              ("; ".join(f"episode {w['episode']}: {md(w['reason'])}" for w in refused) or "none") + ".",
              "- Unusable (the reviewer rejected the whole episode; left out of every figure): " +
              (", ".join(f"episode {md(u)}" for u in result["unusable"]) or "none") + ".",
              "", "## Method", "",
              f"- Draw: every episode index shuffled with seed {seed}"
              f"{'' if revision == 'local' else f' at revision `{revision}`'}, then walked in that order until "
              f"{draw['size']} labelled episodes the import accepts. Walked {len(walk)} episodes: "
              f"{sum(w['result'] == 'sampled' for w in walk)} drawn, "
              f"{sum(w['result'] == 'no labels' for w in walk)} without labels, {len(refused)} refused.",
              "- Audited episodes: " + ", ".join(md(e["episode"]) for e in sorted(
                  episodes, key=lambda e: str(e["episode"]).zfill(12))) + ".",
              "- Error types come from each review: a deleted dataset subtask is an invented step, a renamed one a "
              "wrong name, a subtask the reviewer added a missed step, and an edge moved by more than "
              f"{reviews.BOUNDARY_S:g} s a boundary error. A label the import could not show (shorter than one frame, "
              "or outside the episode) is a malformed span. The reviewer can set any subtask's type by hand, which is "
              "how out of order is recorded.",
              "- Name accuracy: the share of the dataset's subtasks kept with their name (not renamed or deleted), "
              "leaving out subtasks split or merged.",
              "- Boundary F1@50: each dataset subtask is matched to at most one reviewed subtask by time alone "
              "(overlap over union of at least 50%); F1 = 2 x matched / (dataset subtasks + reviewed subtasks), "
              "pooled over the episodes.",
              f"- Median boundary error: the median distance of the edges moved by more than {reviews.BOUNDARY_S:g} s.",
              f"- Intervals: episode-level bootstrap, {RESAMPLES:,} resamples (seed 0), 2.5th to 97.5th percentile.", ""]
    return "\n".join(lines)
