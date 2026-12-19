import { useEffect, useMemo, useRef, useState } from "react";
import { Glyph } from "./Glyph";
import type { VideoItem, View, WalkLevel } from "./types";

export type SaveState = { kind: "idle" } | { kind: "saving" } | { kind: "saved" } | { kind: "failed"; message: string };

interface Props {
  user: string;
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
}

const COUNT_LABELS: [WalkLevel, string][] = [["subtask", "Subtasks"], ["episode", "Episodes"], ["cycle", "Cycles"]];

export function videoStatus(v: VideoItem): "problem" | "not-started" | "in-progress" | "reviewed" {
  if (v.problem) return "problem";
  if (!v.counts || v.revision === 0) return "not-started";
  const [done, total] = v.counts.subtask;
  return total > 0 && done === total ? "reviewed" : "in-progress";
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
        <button className="picker" aria-haspopup="dialog" aria-expanded={p.pickerOpen} onClick={() => p.onPicker(!p.pickerOpen)}>
          {p.current ? `${p.current.factory_id} · ${p.current.worker_id} · ${p.current.clip}` : "Pick a video"}
          <span aria-hidden="true">▾</span>
        </button>
        {p.pickerOpen && <VideoPicker videos={p.videos} error={p.videosError} currentId={p.current?.video_id ?? null} onOpen={p.onOpen} />}
      </div>
      {p.view && (
        <div className="counts" aria-label="Decided per level">
          {COUNT_LABELS.map(([level, label]) => (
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
      <span className="spacer" />
      {p.unsaved > 0 && (
        <span className="unsaved"><span className="num">{p.unsaved}</span> unsaved {p.unsaved === 1 ? "change" : "changes"}</span>
      )}
      <SaveStatus state={p.saveState} onRetry={p.onSave} />
      <button className="btn" onClick={p.onSave} disabled={!p.view}>Save <kbd>⌘S</kbd></button>
      <button className="btn ghost" onClick={p.onSignOut} title={`Signed in as ${p.user}`}>Sign out</button>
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

function VideoPicker({ videos, error, currentId, onOpen }: {
  videos: VideoItem[]; error: string | null; currentId: string | null; onOpen: (id: string) => void;
}) {
  const [factory, setFactory] = useState("all");
  const [worker, setWorker] = useState("all");
  const [status, setStatus] = useState("all");
  const factories = useMemo(() => [...new Set(videos.map((v) => v.factory_id ?? "?"))].sort(), [videos]);
  const workers = useMemo(
    () => [...new Set(videos.filter((v) => factory === "all" || v.factory_id === factory).map((v) => v.worker_id ?? "?"))].sort(),
    [videos, factory],
  );
  const shown = videos.filter((v) =>
    (factory === "all" || v.factory_id === factory) && (worker === "all" || v.worker_id === worker) &&
    (status === "all" || videoStatus(v) === status));
  const groups = new Map<string, VideoItem[]>();
  for (const v of shown) {
    const key = `${v.factory_id} · ${v.worker_id}`;
    groups.set(key, [...(groups.get(key) ?? []), v]);
  }

  return (
    <div className="popover" role="dialog" aria-label="Pick a video">
      <div className="filters">
        <label>Factory
          <select value={factory} onChange={(e) => { setFactory(e.target.value); setWorker("all"); }}>
            <option value="all">All</option>{factories.map((f) => <option key={f}>{f}</option>)}
          </select>
        </label>
        <label>Worker
          <select value={worker} onChange={(e) => setWorker(e.target.value)}>
            <option value="all">All</option>{workers.map((w) => <option key={w}>{w}</option>)}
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
        <p className="meta pad" role="alert">Couldn't load the video list: {error}. Reload the page.</p>
      ) : videos.length === 0 ? (
        <p className="meta pad">
          No videos yet. Put each video in <span className="mono">egocentric_sample/</span>, run{" "}
          <span className="mono">make frames</span>, then Reload.
        </p>
      ) : shown.length === 0 && <p className="meta pad">No videos match these filters.</p>}
      {[...groups.entries()].map(([group, items]) => (
        <div key={group} className="group">
          <div className="group-name">{group}</div>
          {items.map((v) => {
            const st = videoStatus(v);
            return (
              <button key={v.video_id} className={`video-item${v.video_id === currentId ? " current" : ""}`} onClick={() => onOpen(v.video_id)}>
                <span className="mono">{v.clip}</span>
                <span className={`vstatus ${st}`}>{STATUS_LABEL[st]}</span>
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
