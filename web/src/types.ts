// Mirrors robocheck/models.py (ReviewFile) and robocheck/reviews.py (view). Python owns the rules.

export type Level = "cycle" | "episode" | "subtask" | "other";
export type Status = "pending" | "approved" | "rejected";
export type WalkLevel = "cycle" | "episode" | "subtask";
export type Outcome = "success" | "failed";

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
}

export interface Snapshot {
  doc: ReviewFile;
  view: View;
}

/** An open answer: the snapshot and the episode's first frame in its video file. */
export type Opened = Snapshot & { start_frame: number };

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
  | { op: "delete"; id: string };

export interface VideoItem {
  video_id: string;
  dataset: string; // the dataset's short name, or "local"
  task: string | null;
  episode: string; // "ep 12
  problem: string | null;
  revision: number;
  counts: Record<WalkLevel, [number, number]> | null;
  drafted: boolean; // a model's prediction is where the review started: the picker's AI sign until all is decided
}

export const LEVEL_NAMES: Record<Level, string> = {
  cycle: "Cycle",
  episode: "Episode",
  subtask: "Subtask",
  other: "Other",
};
