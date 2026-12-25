"""Prediction file format: what any model (or a hand-written seed) writes for one video.

Frames are 0-based integers within the episode (frame 0 is the record's start_frame in its video file), in
half-open ranges [start_frame, end_frame).
"""
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Level = Literal["cycle", "episode", "subtask", "other"]
Outcome = Literal["success", "failed"]  # how an attempt went: a label on subtasks, like idle, not a review status


def _outcome_on_subtask(level: str, outcome: str | None) -> None:
    if outcome is not None and level != "subtask":
        name = {"cycle": "a cycle", "episode": "an episode", "other": "an other segment"}[level]
        raise ValueError(f"outcome can only rate a subtask, not {name}")


class PredictedSegment(BaseModel):
    level: Level
    start_frame: int = Field(ge=0)
    end_frame: int
    text: str
    confidence: float | None = None
    outcome: Outcome | None = None  # subtasks only; None: not rated

    @model_validator(mode="after")
    def _end_after_start(self):
        if self.end_frame <= self.start_frame:
            raise ValueError(f"end_frame {self.end_frame} must be greater than start_frame {self.start_frame}")
        _outcome_on_subtask(self.level, self.outcome)
        return self


class PredictionFile(BaseModel):
    video_id: str
    model: str
    version: str
    segments: list[PredictedSegment]


# Reviews file: reviews/<video_id>.json, the one canonical record of reviewed labels.

IDLE_LEVELS = ("subtask", "other")  # cycles and episodes are tasks, so they are never idle

Status = Literal["pending", "approved", "rejected"]
# The label mistake a reviewer chose for a predicted subtask (design review DR10/DR11). Null means "from your edits": the
# audit derives the type from the review record. web/src/types.ts mirrors this list (tests/test_models.py checks it).
ErrorType = Literal["wrong_name", "invented", "missed", "boundary", "out_of_order", "none"]


class Original(BaseModel):
    start_frame: int
    end_frame: int
    text: str
    outcome: Outcome | None = None


class Comment(BaseModel):
    author: str
    at: str
    text: str


class Provenance(BaseModel):
    model: str
    version: str
    confidence: float | None = None


class Review(BaseModel):
    status: Status = "pending"
    reviewer: str | None = None
    reviewed_at: str | None = None
    original: Original | None = None  # None for segments a reviewer added
    derived_from: list[str] = []
    comments: list[Comment] = []
    deleted: bool = False  # rejected because it is not a real step (Delete), not just wrong as given (Reject)
    error_type: ErrorType | None = None  # set from the label mistake list; None: derived from the edits


class Segment(BaseModel):
    id: str
    level: Level
    parent_id: str | None = None
    start_frame: int = Field(ge=0)
    end_frame: int
    text: str
    provenance: Provenance
    review: Review = Review()
    validation_error: str | None = None
    idle: bool = False  # a span where nothing useful happens: a label on subtask and other segments, not a status
    outcome: Outcome | None = None  # a subtask's attempt succeeded or failed; None: not rated

    @model_validator(mode="after")
    def _end_after_start(self):
        # No segment id in these messages: reviews.LoadError names the segment once.
        if self.end_frame <= self.start_frame:
            raise ValueError(f"end_frame {self.end_frame} must be greater than start_frame {self.start_frame}")
        if self.idle and self.level not in IDLE_LEVELS:
            article = "an" if self.level == "episode" else "a"
            raise ValueError(f"idle can only mark a subtask or an other segment, not {article} {self.level}")
        _outcome_on_subtask(self.level, self.outcome)
        return self


class EpisodeRecord(BaseModel):
    """episodes/<video_id>.json: one reviewable episode. A LeRobot dataset packs many episodes into one video file, so
    the record names the file (relative to the data folder) and the episode's frames in it, [start_frame, start_frame
    + num_frames); the review counts frames from 0 at start_frame. The import writes it after checking the file."""
    file: str
    start_frame: int = Field(ge=0, strict=True)  # strict: a hand-edited "900" or true is an error, not a count
    num_frames: int = Field(gt=0, strict=True)
    fps: float = Field(gt=0, allow_inf_nan=False, strict=True)
    task: str | None = None
    dataset: str | None = None  # owner/name, as on the Hugging Face Hub
    episode_index: int | None = Field(None, strict=True)
    camera: str | None = None

    @model_validator(mode="after")
    def _file_inside_the_data_folder(self):
        path = PurePosixPath(self.file)
        if path.is_absolute() or ".." in path.parts or "\\" in self.file or not self.file:
            raise ValueError(f"file {self.file!r} must be a path inside the data folder, like downloads/x/file-000.mp4")
        return self


class VideoInfo(BaseModel):
    video_id: str
    fps: float = Field(gt=0, allow_inf_nan=False)
    num_frames: int = Field(gt=0)


class PredictionSet(BaseModel):
    file: str  # the draft's file name (tasks.Draft.file), never a path: the page sends it back on save
    model: str
    version: str

    @model_validator(mode="after")
    def _file_is_a_name(self):
        if not self.file or "/" in self.file or "\\" in self.file or self.file.startswith("."):
            raise ValueError(f"prediction_set file {self.file!r} must be a file name, not a path")
        return self


class ReviewFile(BaseModel):
    video: VideoInfo
    prediction_set: PredictionSet | None = None
    revision: int = 0  # 0 = built from predictions, never saved; each save writes revision + 1
    saved_at: str | None = None
    saved_by: str | None = None
    segments: list[Segment]

    @model_validator(mode="after")
    def _ids_unique(self):
        ids = [s.id for s in self.segments]
        if repeated := sorted({i for i in ids if ids.count(i) > 1 or not i.strip()}):
            raise ValueError(f"every segment needs its own id; repeated or empty: {repeated}")
        return self


def live(segments: list[Segment]) -> list[Segment]:
    """Segments the hierarchy rules apply to. Rejected segments stay in the file but are ignored (eng review D5)."""
    return [s for s in segments if s.review.status != "rejected"]


# Taxonomy file (passed with --taxonomy): the fixed label list a model trains on and predicts.

class EpisodeType(BaseModel):
    text: str
    subtasks: list[str] = Field(min_length=1)  # in the order they happen


class CycleType(BaseModel):
    text: str
    episodes: list[EpisodeType] = Field(min_length=1)  # in the order they happen


class Taxonomy(BaseModel):
    name: str
    description: str = ""
    videos: str = "*"  # which video ids this list labels, as a glob ("pick_cup_*")
    cycles: list[CycleType] = Field(min_length=1)
    aliases: dict[str, str] = {}  # reviewer text -> subtask label, for reviews written before this list

    @model_validator(mode="after")
    def _labels_unique(self):
        labels = self.subtask_labels()
        repeated = sorted({label for label in labels if labels.count(label) > 1})
        if repeated:
            raise ValueError(f"each subtask label must appear once; repeated: {repeated}")
        unknown = sorted(set(self.aliases.values()) - set(labels))
        if unknown:
            raise ValueError(f"aliases point at labels that are not subtasks: {unknown}")
        return self

    def subtask_labels(self) -> list[str]:
        return [s for c in self.cycles for e in c.episodes for s in e.subtasks]
