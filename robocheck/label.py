"""Label from scratch: an AI model drafts an episode's subtasks by following the task's labelling guide.

guides/<key>.md says how to label one task, in the user's words; the step names are its "### " headings under "## Steps".
The model sees the episode as sheets of still frames with their times, and answers with each step's name and start. A
step lasts until the next one starts, as in LeRobot, so an answer can't leave a gap or an overlap. An answer that can't
be used is asked for once more with the reason; then the episode is reported, never filled in.

One run is labelling/<key>/<n>/: a draft per episode (<video_id>.ai<n>.json), the guide it followed and run.json with the
model, tokens and failures, written after every episode, so stopping keeps what is done.
"""
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, NamedTuple

from . import learn, lerobot, library, llm, stills, tasks
from .models import EpisodeRecord, PredictedSegment, PredictionFile

GUIDES = "guides"
PILOT = 4
PER_SECOND = 2  # still frames shown per second of video

SYSTEM = """You label videos of robots for a robot-learning dataset. You get a labelling guide written by the dataset's \
owner and one episode as sheets of still frames. Frames run left to right, then top to bottom; the number in a frame's \
corner is its time in seconds.

Split the episode into the steps the robot does, in order. Give each step's name and the time it starts. A step lasts \
until the next one starts, and the last one until the end of the episode.
- Use only the step names listed, spelled exactly as listed. A step done several times is listed each time.
- Follow the guide on when a step starts and on special cases. It was written by someone who knows this data.
- Label what the frames show, including mistakes and repeated tries, not what the task should look like.
- Before naming a time, compare the frames around it. A start may fall between two frames."""


class Guide(NamedTuple):
    text: str
    steps: list[str]


def guide_path(root: Path, key: str) -> Path:
    return root / GUIDES / f"{key}.md"


def template(task: str) -> str:
    return f"""# Labelling guide: {task}

## What the videos show


## Steps

### first step name
Starts when
Ends when

### second step name
Starts when
Ends when

## Special cases


## How exact

"""


def parse_guide(text: str, name: str) -> Guide:
    """The guide and its step names; a ValueError says what is missing."""
    section, sections, steps = None, {}, []
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip().lower()
        elif line.startswith("### ") and section == "steps":
            steps.append(" ".join(line[4:].split()))
        elif section and line.strip():
            sections.setdefault(section, []).append(line)
    if "what the videos show" not in sections:
        raise ValueError(f'{name}: write what the videos show, under "## What the videos show"')
    if not steps:
        raise ValueError(f'{name}: list the steps under "## Steps", each as a line like "### pick up mug"; '
                         "Claude does not choose the names itself")
    if unnamed := [s for s in steps if s in ("", "first step name", "second step name")]:
        raise ValueError(f"{name}: give every step its name ({len(unnamed)} still to do)")
    if twice := sorted({s for s in steps if steps.count(s) > 1}):
        raise ValueError(f"{name}: listed twice: {', '.join(twice)}")
    return Guide(text, steps)


def read_guide(root: Path, key: str) -> Guide:
    return parse_guide(guide_path(root, key).read_text(), f"{GUIDES}/{key}.md")


# ---------------------------------------------------------------- one episode

def schema(steps: list[str]) -> dict:
    step = {"type": "object", "additionalProperties": False, "required": ["name", "start"],
            "properties": {"name": {"type": "string", "enum": steps}, "start": {"type": "number"}}}
    return {"type": "object", "additionalProperties": False, "required": ["steps"],
            "properties": {"steps": {"type": "array", "items": step}}}


def segments(data: dict, steps: list[str], fps: float, num_frames: int) -> list[PredictedSegment]:
    """The answer as subtasks. A llm.BadAnswer says everything that is wrong with it."""
    given = data.get("steps")
    if not isinstance(given, list) or not given:
        raise llm.BadAnswer("it lists no steps")
    wrong, starts = [], []
    for i, step in enumerate(given, 1):
        name, start = (step.get("name"), step.get("start")) if isinstance(step, dict) else (None, None)
        if name not in steps:
            wrong.append(f"step {i}: {name!r} is not one of the listed step names")
        if isinstance(start, bool) or not isinstance(start, (int, float)) or not math.isfinite(start):
            wrong.append(f"step {i}: the start {start!r} is not a time")
        elif not 0 <= round(start * fps) < num_frames:
            wrong.append(f"step {i}: starts at {start} s, outside the episode (0 to {num_frames / fps:.1f} s)")
        elif starts and round(start * fps) <= starts[-1]:
            wrong.append(f"step {i}: starts at {start} s, not after the step before it")
        else:
            starts.append(round(start * fps))
    if wrong:
        raise llm.BadAnswer("; ".join(wrong))
    return [PredictedSegment(level="subtask", start_frame=a, end_frame=b, text=step["name"])
            for step, a, b in zip(given, starts, [*starts[1:], num_frames])]


def question(root: Path, record: EpisodeRecord, guide: Guide) -> list[str | bytes]:
    """The guide, then every sheet after a line with its times, then what to do."""
    sheets = stills.time_sheets(root / record.file, record.start_frame, record.fps, record.num_frames, PER_SECOND)
    parts: list[str | bytes] = [f"<guide>\n{guide.text.strip()}\n</guide>"]
    for i, (first, last, image) in enumerate(sheets, 1):
        parts += [f"Sheet {i} of {len(sheets)}: {first:.1f} s to {last:.1f} s", stills.jpeg(image)]
    return [*parts, f"The task: {record.task}. The episode is {record.num_frames / record.fps:.1f} s long. The step names: "
                    f"{json.dumps(guide.steps, ensure_ascii=False)}. Give its steps in order, each with its start in seconds."]


def draft(root: Path, record: EpisodeRecord, guide: Guide, model: llm.Model
          ) -> tuple[list[PredictedSegment], list[llm.Answer]]:
    """The episode's subtasks and every answer paid for. llm.NoAnswer if there is no usable one."""
    parts, wanted, answers, why = question(root, record, guide), schema(guide.steps), [], ""
    for _ in range(2):
        try:
            answers.append(llm.ask(model, SYSTEM, parts + [why] * bool(why), wanted))
            return segments(answers[-1].data, guide.steps, record.fps, record.num_frames), answers
        except llm.BadAnswer as err:
            before = f" It was: {json.dumps(answers[-1].data)[:4000]}" if answers else ""
            why = f"An earlier answer could not be used: {err}.{before} Look again and give a full, corrected answer."
            problem = err
    raise llm.NoAnswer(f"no usable answer in two tries: {problem}")


# ---------------------------------------------------------------- a run

def choose(root: Path, task: tasks.TaskFile, episodes: list[int] | None, rest: bool) -> list[tasks.TaskEpisode]:
    """The episodes to draft: those asked for; all with no saved review and no AI draft yet (rest); or a pilot of the
    first such ones, never test episodes, as the guide is improved on what the pilot got wrong."""
    if episodes is not None:
        if unknown := sorted(set(episodes) - {e.episode_index for e in task.episodes}):
            raise ValueError(f"not imported for this task: episodes {', '.join(map(str, unknown))}")
        return [e for e in task.episodes if e.episode_index in episodes]
    runs = tasks.ai_runs(root, task.key)
    left = [e for e in task.episodes if not (root / "reviews" / f"{e.video_id}.json").exists()
            and not any(tasks.ai_path(root, task.key, n, e.video_id).exists() for n in runs)]
    return left if rest else [e for e in left if not e.test][:PILOT]


def try_again(root: Path, task: tasks.TaskFile) -> list[tasks.TaskEpisode]:
    """Up to PILOT episodes to try the guide on when it changed after the last run: those drafted that nobody has reviewed,
    then new ones. Never test episodes."""
    runs = tasks.ai_runs(root, task.key)
    if not runs or (tasks.ai_path(root, task.key, runs[-1], "x").parent / "guide.md").read_text() == guide_path(root, task.key).read_text():
        return []
    left = [e for e in task.episodes if not e.test and not (root / "reviews" / f"{e.video_id}.json").exists()]
    drafted = lambda e: any(tasks.ai_path(root, task.key, n, e.video_id).exists() for n in runs)  # noqa: E731
    return sorted(left, key=lambda e: not drafted(e))[:PILOT]


def picture_tokens(root: Path, records: list[EpisodeRecord]) -> int:
    """Claude's tokens for the sheets of these episodes: one per 28 x 28 pixels, partly filled ones counted."""
    total = 0
    w, h = stills.tile_size(root / records[0].file) if records else (0, 0)  # one camera, one size
    for r in records:
        frames = len(stills.sample_frames(r.num_frames, r.fps, PER_SECOND))
        for at in range(0, frames, stills.ROWS * stills.COLUMNS):
            n = min(frames - at, stills.ROWS * stills.COLUMNS)
            cols, rows = min(n, stills.COLUMNS), math.ceil(n / stills.COLUMNS)
            total += (math.ceil((cols * (w + stills.GAP) - stills.GAP) / 28)
                      * math.ceil((rows * (h + stills.GAP) - stills.GAP) / 28))
    return total


def run(root: Path, task: tasks.TaskFile, episodes: list[tasks.TaskEpisode], guide: Guide, model: llm.Model,
        say: Callable[[str], None] = print, log: str = learn.TERMINAL) -> dict:
    """Draft the episodes one by one in a new run folder and return its run.json, telling the page how far it is
    (learn.write_state; the caller holds the lock). llm.CantAsk ends the run early; the drafts written before it stay."""
    now = {"status": "running", "kind": "label", "key": task.key, "stage": "Drafting labels", "pid": os.getpid(), "log": log}
    tell = lambda **new: learn.write_state(root, **{**now, "detail": "", **new})  # noqa: E731
    try:
        about = _run(root, task, episodes, guide, model, say, lambda i: tell(detail=f"{i} of {len(episodes)}"))
    except BaseException as err:  # KeyboardInterrupt too: Ctrl-C in the terminal is a Stop
        stopped = isinstance(err, KeyboardInterrupt)
        tell(status="stopped" if stopped else "failed", error=str(err) or type(err).__name__)
        raise
    tell(status="done", stage="", number=about["number"], drafted=len(about["drafted"]), failed=len(about["failed"]))
    return about


def _run(root, task, episodes, guide, model, say, at) -> dict:
    number = max(tasks.ai_runs(root, task.key), default=0) + 1
    folder = tasks.ai_path(root, task.key, number, "x").parent
    tasks.write_atomic(folder / "guide.md", guide.text)
    about = {"number": number, "model": model.name, "server": model.address, "asked": [e.episode_index for e in episodes],
             "started": time.time(), "drafted": {}, "failed": {}, "stopped": None}
    save = lambda: tasks.write_atomic(folder / "run.json", json.dumps(about, indent=1))  # noqa: E731
    save()
    for i, e in enumerate(episodes, 1):
        at(i)
        try:
            record = library.read_record(root, e.video_id)
            if record is None:
                raise ValueError(f"{library.EPISODES}/{e.video_id}.json is missing; import the episode again")
            subtasks, answers = draft(root, record, guide, model)
        except llm.CantAsk as err:
            about["stopped"] = str(err)
            save()
            raise
        except (llm.NoAnswer, ValueError, OSError, subprocess.CalledProcessError) as err:
            about["failed"][e.video_id] = str(err)
            say(f"  episode {e.episode_index}: FAILED, {err}")
        else:
            pred: PredictionFile = lerobot.episode_prediction(e.video_id, record, subtasks, answers[-1].model, f"ai{number}")
            tasks.write_atomic(tasks.ai_path(root, task.key, number, e.video_id), pred.model_dump_json(indent=1))
            about["drafted"][e.video_id] = {"model": answers[-1].model, "steps": len(subtasks), "tries": len(answers),
                                            "tokens_in": sum(a.tokens_in for a in answers),
                                            "tokens_out": sum(a.tokens_out for a in answers)}
            say(f"  episode {e.episode_index}: {len(subtasks)} steps")
        save()
    return about


def spent(about: dict) -> float | None:
    """What a run cost at list price, in US$; None when a model's price is not known."""
    costs = [llm.cost(d["model"], d["tokens_in"], d["tokens_out"]) for d in about["drafted"].values()]
    return None if None in costs else sum(costs)


# ---------------------------------------------------------------- the app's page

def page(root: Path, task: tasks.TaskFile) -> dict:
    """What the Overview shows for labelling with Claude: whether there is a key (never the key), the guide, what the
    next run would send and cost, and how the last one went."""
    from . import handoff  # it uses this module

    path, model, runs = guide_path(root, task.key), llm.Model(), tasks.ai_runs(root, task.key)
    text = path.read_text() if path.exists() else template(task.task)
    try:
        parse_guide(text, "The guide")
        problem = None
    except ValueError as err:
        problem = str(err)
    pilot = not any((root / tasks.LABELLING / task.key).glob("*/*.ai*.json"))  # until a run has drafted something
    episodes = choose(root, task, None, rest=not pilot)
    records = [r for e in episodes if (r := library.read_record(root, e.video_id))]
    last = None
    if runs:
        about = json.loads((tasks.ai_path(root, task.key, runs[-1], "x").parent / "run.json").read_text())
        video = {e.episode_index: e.video_id for e in task.episodes}

        def how(episode: int) -> dict:
            if done := about["drafted"].get(video[episode]):
                return {"episode": episode, "state": "drafted", "steps": done["steps"]}
            if why := about["failed"].get(video[episode]):
                return {"episode": episode, "state": "failed", "why": why}
            return {"episode": episode, "state": "left"}
        last = {"number": runs[-1], "drafted": len(about["drafted"]), "cost": spent(about), "stopped": about["stopped"],
                "started": about.get("started"), "episodes": [how(e) for e in about["asked"]]}
    again = [] if pilot or problem else [e.episode_index for e in try_again(root, task)]
    return {"again": again, "key_saved": model.address in llm.saved_keys(), "model": model.name, "guide": text,
            "guide_problem": problem, "pilot": pilot, "episodes": [e.episode_index for e in episodes],
            "minutes": sum(r.num_frames / r.fps for r in records) / 60,
            "cost": llm.cost(model.name, picture_tokens(root, records), 0), "last": last,
            "handoff": handoff.waiting(root, task.key), "batch": handoff.BATCH}


def start(root: Path, key: str, episodes: list[int]) -> None:
    """Draft these episodes with Claude in a process of its own (learn.spawn)."""
    if llm.Model().address not in llm.saved_keys():
        raise learn.Refused("Paste an Anthropic API key first")
    try:
        read_guide(root, key)
    except (ValueError, FileNotFoundError) as err:
        raise learn.Refused(str(err) if isinstance(err, ValueError) else "Write the labelling guide first") from err
    learn.spawn(root, key, "robocheck.label", root / tasks.LABELLING / key / "log.txt", [str(e) for e in episodes], kind="label")


if __name__ == "__main__":  # started by start(), which passes the lock it holds
    with os.fdopen(int(sys.argv[3]), "a"):
        folder, name = Path(sys.argv[1]), sys.argv[2]
        found = tasks.load(folder, name)
        run(folder, found, choose(folder, found, [int(e) for e in sys.argv[4:]], False), read_guide(folder, name), llm.Model(),
            log=f"{tasks.LABELLING}/{name}/log.txt")
