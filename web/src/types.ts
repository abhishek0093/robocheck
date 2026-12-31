// Mirrors robocheck/models.py (ReviewFile) and robocheck/reviews.py (view). Python owns the rules.

export type Level = "cycle" | "episode" | "subtask" | "other";
export type Status = "pending" | "approved" | "rejected";
export type WalkLevel = "cycle" | "episode" | "subtask";
export type Outcome = "success" | "failed";
// The label mistake a reviewer chose; null: derived from the edits. Mirrors ErrorType in robocheck/models.py.
export type ErrorType = "wrong_name" | "invented" | "missed" | "boundary" | "out_of_order" | "none";

export interface Segment {
  id: string;
  level: Level;
  parent_id: string | null;
  start_frame: number;
  end_frame: number;
  text: string;
  provenance: { model: string; version: string; confidence: number | null };
  review: {
    status: Status;
    reviewer: string | null;
    reviewed_at: string | null;
    original: { start_frame: number; end_frame: number; text: string; outcome: Outcome | null } | null;
    derived_from: string[];
    comments: { author: string; at: string; text: string }[];
    deleted: boolean; // rejected because it is not a real step (Delete), not just wrong as given
    error_type: ErrorType | null; // the label mistake a reviewer chose; null: derived from the edits
  };
  validation_error: string | null;
  idle: boolean; // a subtask or other segment where nothing useful happens; a label, not a rejection
  outcome: Outcome | null; // a subtask's attempt succeeded or failed; null: not rated
}

export interface ReviewFile {
  video: { video_id: string; fps: number; num_frames: number };
  prediction_set: { file: string; model: string; version: string } | null;
  revision: number;
  saved_at: string | null;
  saved_by: string | null;
  segments: Segment[];
}

export interface View {
  labels: Record<string, string>;
  edited: Record<string, boolean>;
  walk: Record<WalkLevel, string[]>;
  counts: Record<WalkLevel, [number, number]>;
  children: Record<string, [number, number]>;
  errors: number;
  first_pending: string | null;
  covered: string[]; // rejected segments out of the way: replaced, split or reviewer-added (drawn thin, not walked)
  mistakes: Record<string, string[]>; // each subtask's label mistakes from the edits, before error_type (DR10)
}

export interface Snapshot {
  doc: ReviewFile;
  view: View;
}

/** A label the import could not show (imports/<prediction file>.skipped.json, design DR5). */
export interface Skipped { text: string; start_s: number; end_s: number; reason: string; kept: boolean }

/** An open answer: the snapshot, the episode's first frame in its video file, the step names of the task's other
 *  episodes with their uses (the name list, eng D24/D25) and the labels the import left out. */
export type Opened = Snapshot & { start_frame: number; names: [string, number][]; skipped: Skipped[]; drafts: DraftVersion[];
  locked: boolean }; // locked: a dataset's episode, whose frames and task name the dataset sets

/** A version of the labels a review of the episode can start from (robocheck/tasks.py), the default first. */
export interface DraftVersion { file: string; label: string; by: "people" | "machine" }

/** An apply answer; changed is false for a no-op edit, which adds no undo step (ENG-10). */
export type Applied = Snapshot & { changed: boolean };

export type Edit =
  | { op: "set_status"; id: string; status: Status }
  | { op: "set_text"; id: string; text: string }
  | { op: "comment"; id: string; text: string }
  | { op: "set_outcome"; id: string; outcome: Outcome }
  | { op: "set_bounds"; id: string; start_frame: number; end_frame: number; push?: boolean }
  | { op: "add"; level: Level; start_frame: number; end_frame: number; text: string; idle?: boolean;
      status?: "pending" | "approved"; trim?: boolean } // trim: take only the frames it covers from its live siblings
  | { op: "split"; id: string; at_frame: number }
  | { op: "merge"; id: string; with_id: string }
  | { op: "delete"; id: string }
  | { op: "set_error_type"; id: string; error_type: ErrorType | null }; // null: back to "From your edits"

export type ReviewStatus = "not-started" | "in-progress" | "reviewed"; // decided by reviews.status, never here

export interface VideoItem {
  video_id: string;
  dataset: string; // the dataset's short name, or "local"
  task: string | null;
  episode: string; // "ep 12"
  problem: string | null;
  revision: number;
  status: ReviewStatus;
  task_key: string | null; // the dataset, task and camera it belongs to; null: a video file of its own
  counts: Record<WalkLevel, [number, number]> | null;
  drafted: boolean; // a model's prediction is where the review started: the picker's AI sign until all is decided
}

/** The last model update, models/run.json (robocheck/learn.py). */
export interface RunState {
  status: "running" | "stopped" | "failed" | "done";
  key: string;
  stage: string;
  detail: string;
  log: string;
  error?: string;
  number?: number;
  verdict?: string | null; // null: the run only wrote drafts
  kind?: "label" | "add" | "write"; // drafting labels, adding data or writing the dataset; none: a model update
  drafted?: number; failed?: number;
  how?: "check" | "scratch"; added?: number; refused?: string[]; first?: string; // add: how many came, which could not, the first one's video id
  out?: string; episodes?: number; left_out?: string[]; copy?: string; // write: the new folder and what is in it
}

export type LabelsBy = "people" | "machine";

/** What Check found at a folder or a Hugging Face name (robocheck/add_data.py, look). */
export type Found =
  | { kind: "videos"; source: string; videos: number; width: number; height: number; name: string }
  | { kind: "collection"; source: string; datasets: string[] } // a repo that holds many datasets
  | { kind: "dataset"; hub: boolean; source: string; name: string; labelled: boolean; cameras: string[]; camera: string;
      episodes: number; tasks: [string, number][]; task_count: number; /* tasks: at most 200 of them */ task: string; left: number; imported: number; labels_by: LabelsBy | null; /* as given when it was added */ count: number; need_mb: number; free_mb: number | null };

/** Labelling a task with Claude (robocheck/label.py, page). */
export interface LabelPage {
  key_saved: boolean; model: string;
  guide: string; guide_problem: string | null; // what the guide still lacks
  pilot: boolean; // nothing is drafted yet: the next run is the first try
  episodes: number[]; minutes: number; cost: number | null; // what the next run would send; the pictures' price
  again: number[]; // the guide changed since the last run: episodes to try it on
  last: LabelRun | null; // while one is on: that one
  batch: number; // the most episodes Claude Code gets at a time
  handoff: { episodes: number[]; answered: number; line: string } | null; // prepared for the user's own Claude Code
}

export interface LabelRun {
  number: number; drafted: number; cost: number | null; started: number | null; // seconds since 1970
  stopped: string | null; // why it could not go on
  episodes: { episode: number; state: "drafted" | "failed" | "left"; steps?: number; why?: string }[]; // in the order they are drafted
}

/** One task's Overview, worked out by robocheck/overview.py. */
export interface OverviewData {
  dataset: string; task: string; labels_by: LabelsBy;
  episodes: number; reviewed: number; new: number; left_out: number;
  test: number[]; min_test: number; // the reviewed test episodes
  newest: number | null; current: number | null; // model numbers
  finished: number; // reviews that count
  labelled: boolean; // the dataset came with step labels
  to_review: number; // AI drafts with no saved review
  blocked: string | null; // why Update model can't be pressed
  verdict: { verdict: "better" | "worse" | "close" | "few"; won: number; of: number; new: string; old: string; in_use: boolean } | null;
  unreadable: { episode: number; test: boolean; problem: string }[];
  errors: { episodes: number; kinds: [string, number][] };
  renamed: [string, string, number][];
  fixes: [string, number, number][];
  scores: { name: string; number: number | null; trained_on?: number; mean: number | null; in_use: boolean; scores: Record<string, number> }[];
  names: [string, number, string[]][];
  names_file: string | null;
  run: RunState | null;
  cost: { download_gb: number; minutes: number; drafts: number; draft_minutes: number; missing: string[]; install: string };
}

export const LEVEL_NAMES: Record<Level, string> = {
  cycle: "Cycle",
  episode: "Episode",
  subtask: "Subtask",
  other: "Other",
};
