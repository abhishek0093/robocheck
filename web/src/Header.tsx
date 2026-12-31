import { useEffect, useMemo, useRef, useState } from "react";
import { Glyph } from "./Glyph";
import type { VideoItem, View, WalkLevel } from "./types";

export type SaveState = { kind: "idle" } | { kind: "saving" } | { kind: "saved" } | { kind: "failed"; message: string };

interface Props {
  user: string;
  demo: number | null; // the demo's number of label mistakes; it has no accounts
  videos: VideoItem[];
  videosError: string | null;
  current: VideoItem | null;
  view: View | null;
  unsaved: number;
  saveState: SaveState;
  pickerOpen: boolean;
  onPicker: (open: boolean) => void;
  onOpen: (id: string) => void;
  onSave: () => void;
  onNextError: () => void;
  onSignOut: () => void;
  locked: boolean; // a dataset's episode: it has no cycles to count
  hasNext: boolean;
  runLine: string | null; // a model update that is on, or ended and was not looked at yet
  onRunLine: () => void;
  onNew: (() => void) | null; // null: the demo, which adds nothing
  onOverview: (() => void) | null; // null: the episode belongs to no dataset task
  onNext: () => void;
}

const COUNT_LABELS: [WalkLevel, string][] = [["subtask", "Subtasks"], ["episode", "Episodes"], ["cycle", "Cycles"]];

export function videoStatus(v: VideoItem): "problem" | "not-started" | "in-progress" | "reviewed" {
  if (v.problem) return "problem";
  return v.status;
}

const STATUS_LABEL = { "problem": "Problem", "not-started": "Not started", "in-progress": "In progress", "reviewed": "Reviewed" };

export function Header(p: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const { pickerOpen, onPicker } = p;
  useEffect(() => {
    if (!pickerOpen) return;
    const onDown = (e: MouseEvent) => {
      if (!wrapRef.current?.contains(e.target as Node)) onPicker(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onPicker(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [pickerOpen, onPicker]);

  return (
    <header className="bar">
      <span className="wordmark">robocheck</span>
      <div className="picker-wrap" ref={wrapRef}>
        <button className="picker" id="picker" aria-haspopup="dialog" aria-expanded={p.pickerOpen} onClick={() => p.onPicker(!p.pickerOpen)}>
          {p.current ? `${p.current.dataset} · ${p.current.episode}` : "Pick an episode"}
          <span aria-hidden="true">▾</span>
        </button>
        {p.pickerOpen && <VideoPicker videos={p.videos} error={p.videosError} current={p.current} onOpen={p.onOpen} onNew={p.onNew} />}
      </div>
      {p.view && (
        <div className="counts" aria-label="Decided per level">
          {COUNT_LABELS.filter(([level]) => !(p.locked && level === "cycle")).map(([level, label]) => (
            <span key={level}>
              {label} <span className="num">{p.view!.counts[level][0]}</span>
              <span className="dimnum">/{p.view!.counts[level][1]}</span>
            </span>
          ))}
          {p.view.errors > 0 && (
            <button className="errlink" onClick={p.onNextError} title="Go to the next flagged segment">
              <Glyph name="error" />Errors <span className="mono">{p.view.errors}</span>
            </button>
          )}
        </div>
      )}
      {p.onOverview && <button className="linkbtn" id="overview-link" onClick={p.onOverview}>Overview</button>}
      {p.runLine && <button className="linkbtn runline" role="status" title={p.runLine} onClick={p.onRunLine}>{p.runLine}</button>}
      <span className="spacer" />
      {p.unsaved > 0 && (
        <span className="unsaved"><span className="num">{p.unsaved}</span> unsaved {p.unsaved === 1 ? "change" : "changes"}</span>
      )}
      <SaveStatus state={p.saveState} onRetry={p.onSave} />
      <button className="btn" onClick={p.onSave} disabled={!p.view}>Save <kbd>⌘S</kbd></button>
      <button className="btn" onClick={p.onNext} disabled={!p.view || !p.hasNext}
        title={p.view && !p.hasNext ? "No other episode of this task is left to review" : "Save, then open the next episode of this task to review"}>
        Next episode <kbd>⇧J</kbd></button>
      {p.demo === null
        ? <button className="btn ghost" onClick={p.onSignOut} title={`Signed in as ${p.user}`}>Sign out</button>
        : <span className="meta demo-note">Demo: {p.demo} label mistakes to find</span>}
    </header>
  );
}

function SaveStatus({ state, onRetry }: { state: SaveState; onRetry: () => void }) {
  if (state.kind === "saving") return <span className="save-status" role="status">Saving…</span>;
  if (state.kind === "saved") return <span className="save-status saved" role="status"><Glyph name="approved" />Saved</span>;
  if (state.kind === "failed")
    return (
      <span className="save-status failed" role="alert" title={state.message}>
        Save failed · <button className="linkbtn" onClick={onRetry}>Retry</button>
      </span>
    );
  return null;
}

function VideoPicker({ videos, error, current, onOpen, onNew }: {
  videos: VideoItem[]; error: string | null; current: VideoItem | null; onOpen: (id: string) => void; onNew: (() => void) | null;
}) {
  const [dataset, setDataset] = useState(current?.dataset ?? "all"); // each opening starts at the dataset being reviewed
  const [task, setTask] = useState("all");
  const [status, setStatus] = useState("all");
  const datasets = useMemo(() => [...new Set(videos.map((v) => v.dataset))].sort(), [videos]);
  const tasks = useMemo(
    () => [...new Set(videos.filter((v) => dataset === "all" || v.dataset === dataset).map((v) => v.task ?? "No task"))].sort(),
    [videos, dataset],
  );
  const shown = videos.filter((v) =>
    (dataset === "all" || v.dataset === dataset) && (task === "all" || (v.task ?? "No task") === task) &&
    (status === "all" || videoStatus(v) === status));
  const groups = new Map<string, VideoItem[]>();
  for (const v of shown) {
    const key = `${v.dataset} · ${v.task ?? "No task"}`;
    groups.set(key, [...(groups.get(key) ?? []), v]);
  }

  return (
    <div className="popover" role="dialog" aria-label="Pick an episode">
      {onNew && <button className="new-task" onClick={onNew}>+ New task</button>}
      <div className="filters">
        <label>Dataset
          <select value={dataset} onChange={(e) => { setDataset(e.target.value); setTask("all"); }}>
            <option value="all">All</option>{datasets.map((d) => <option key={d}>{d}</option>)}
          </select>
        </label>
        <label>Task
          <select value={task} onChange={(e) => setTask(e.target.value)}>
            <option value="all">All</option>{tasks.map((t) => <option key={t}>{t}</option>)}
          </select>
        </label>
        <label>Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="all">All</option>
            {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
      </div>
      {error ? (
        <p className="meta pad" role="alert">Couldn't load the episode list: {error}. Reload the page.</p>
      ) : videos.length === 0 ? (
        <p className="meta pad">
          No episodes yet. Add your own with New task.
        </p>
      ) : shown.length === 0 && <p className="meta pad">No episodes match these filters.</p>}
      {[...groups.entries()].map(([group, items]) => (
        <div key={group} className="group">
          <div className="group-name">{group}</div>
          {items.map((v) => {
            const st = videoStatus(v);
            return (
              <button key={v.video_id} className={`video-item${v.video_id === current?.video_id ? " current" : ""}`} onClick={() => onOpen(v.video_id)}>
                <span className="mono">{v.episode}</span>
                <span className={`vstatus ${st}`}>
                  {st === "reviewed" ? <Glyph name="approved" />
                    : st !== "problem" && v.drafted && <Glyph name="model" title="Model draft to review" />}
                  {STATUS_LABEL[st]}
                </span>
                {v.counts && !v.problem && (
                  <span className="meta">subtasks <span className="mono">{v.counts.subtask[0]}/{v.counts.subtask[1]}</span></span>
                )}
                {v.problem && <span className="problem">{v.problem}</span>}
              </button>
            );
          })}
        </div>
      ))}
    </div>
  );
}
