import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { blockClass, blockTitle, cropGuides, paintOrder, pushPreview, zoomBlockKind } from "./blocks";
import { formatFrame, frameAt, playRange, timecode, timeOf } from "./frames";
import { Glyph, glyphFor, STATUS_WORD } from "./Glyph";
import { slide } from "./motion";
import { zoomWindow } from "./nav";
import type { ReviewFile, Segment, View } from "./types";

export interface PlayerHandle {
  playSegment: (seg: Segment) => void;
  toggle: () => void;
  step: (frames: number) => void;
  /** The frame on screen, or the one a step or seek is heading to before its seek settles. */
  frame: () => number | null;
}

interface Props {
  src: string;
  doc: ReviewFile;
  view: View;
  selected: Segment | null;
  loop: boolean;
  playhead: number;
  onPlayhead: (frame: number) => void;
  onSelect: (id: string) => void;
  onBounds: (id: string, start: number, end: number) => void;
  banner: ReactNode;
  toast: ReactNode;
}

type FrameCallbackVideo = HTMLVideoElement & {
  requestVideoFrameCallback?: (cb: (now: number, meta: { mediaTime: number }) => void) => number;
  cancelVideoFrameCallback?: (handle: number) => void;
};

export const Stage = forwardRef<PlayerHandle, Props>(function Stage(p, ref) {
  const videoRef = useRef<FrameCallbackVideo>(null);
  const rangeRef = useRef<{ id: string; from: number; to: number } | null>(null);
  const loopRef = useRef(p.loop);
  // The frame on screen. While playing, the decoder can run a frame ahead of what is presented, so
  // pausing snaps the player back to this frame, and stepping and [ ] count from it.
  const shownRef = useRef<number | null>(null);
  // The reviewer moved the playhead (a step or click-to-seek) since the segment last played or reached its end.
  const movedRef = useRef(false);
  // Playback started past the segment's padded end, so it runs on instead of pausing there.
  const freeRef = useRef(false);
  const [paused, setPaused] = useState(true);
  const [ready, setReady] = useState(false);
  const [spinner, setSpinner] = useState(false);
  const [videoError, setVideoError] = useState<string | null>(null);
  const fps = p.doc.video.fps;
  const lastFrameTime = p.doc.video.num_frames / fps;
  const covered = useMemo(() => new Set(p.view.covered), [p.view.covered]);

  loopRef.current = p.loop;

  // When the selected segment's bounds are edited, playback and replay follow the new range.
  const sel = p.selected;
  useEffect(() => {
    if (!sel || rangeRef.current?.id !== sel.id) return;
    rangeRef.current = { id: sel.id, ...playRange(sel.start_frame, sel.end_frame, fps, p.doc.video.num_frames) };
  }, [sel?.id, sel?.start_frame, sel?.end_frame, fps, p.doc.video.num_frames]);

  // Pause at the padded end (design D13), checked on every presented frame. timeupdate is a coarse backup.
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    let handle = 0;
    const atEnd = (t: number) => {
      const r = rangeRef.current;
      if (!r || freeRef.current || v.paused || t < r.to - 0.5 / fps) return;
      movedRef.current = false;
      if (loopRef.current) v.currentTime = r.from;
      else v.pause();
    };
    const show = (f: number) => {
      shownRef.current = f;
      p.onPlayhead(f);
    };
    const onFrame = (_: number, meta: { mediaTime: number }) => {
      show(frameAt(meta.mediaTime, fps));
      atEnd(meta.mediaTime);
      if (!v.paused) handle = v.requestVideoFrameCallback!(onFrame);
    };
    const onPlay = () => {
      setPaused(false);
      if (v.requestVideoFrameCallback) handle = v.requestVideoFrameCallback(onFrame);
    };
    const onTime = () => {
      if (!v.requestVideoFrameCallback) {
        show(frameAt(v.currentTime, fps));
        atEnd(v.currentTime);
      }
    };
    const onSettled = () => {
      setSpinner(false);
      clearTimeout(spinTimer);
      if (v.paused) show(frameAt(v.currentTime, fps));
    };
    const onPause = () => {
      setPaused(true);
      const shown = shownRef.current;
      if (shown !== null && frameAt(v.currentTime, fps) !== shown) v.currentTime = timeOf(shown, fps);
      else onSettled();
    };
    let spinTimer = 0;
    const onWaiting = () => {
      clearTimeout(spinTimer);
      spinTimer = window.setTimeout(() => setSpinner(true), 300);
    };
    v.addEventListener("play", onPlay);
    v.addEventListener("timeupdate", onTime);
    v.addEventListener("seeked", onSettled);
    v.addEventListener("playing", onSettled);
    v.addEventListener("pause", onPause);
    v.addEventListener("waiting", onWaiting);
    v.addEventListener("seeking", onWaiting);
    return () => {
      clearTimeout(spinTimer);
      if (handle && v.cancelVideoFrameCallback) v.cancelVideoFrameCallback(handle);
      v.removeEventListener("play", onPlay);
      v.removeEventListener("timeupdate", onTime);
      v.removeEventListener("seeked", onSettled);
      v.removeEventListener("playing", onSettled);
      v.removeEventListener("pause", onPause);
      v.removeEventListener("waiting", onWaiting);
      v.removeEventListener("seeking", onWaiting);
    };
  }, [fps, p.onPlayhead]);

  // Space, the play button and a click on the video. At the segment's padded end Space replays the segment;
  // after a step or click-to-seek it plays from the playhead, running on when that is past the end.
  function toggle() {
    const v = videoRef.current;
    const r = rangeRef.current;
    if (!v) return;
    if (!v.paused) return v.pause();
    const past = r !== null && v.currentTime >= r.to - 0.5 / fps;
    if (r && !movedRef.current && (past || v.currentTime < r.from)) {
      v.currentTime = r.from;
      freeRef.current = false;
    } else {
      freeRef.current = past;
    }
    void v.play().catch(() => {});
  }

  function seek(frame: number) {
    const v = videoRef.current;
    if (!v) return;
    v.pause();
    const target = Math.min(p.doc.video.num_frames - 1, Math.max(0, frame));
    movedRef.current = true;
    shownRef.current = target;
    v.currentTime = timeOf(target, fps);
  }

  useImperativeHandle(ref, () => ({
    playSegment(seg) {
      const v = videoRef.current;
      if (!v) return;
      rangeRef.current = { id: seg.id, ...playRange(seg.start_frame, seg.end_frame, fps, p.doc.video.num_frames) };
      movedRef.current = false;
      freeRef.current = false;
      v.currentTime = rangeRef.current.from;
      void v.play().catch(() => {});
    },
    toggle,
    step(frames) {
      const v = videoRef.current;
      if (v) seek((shownRef.current ?? frameAt(v.currentTime, fps)) + frames);
    },
    frame: () => shownRef.current,
  }), [fps, p.doc.video.num_frames]);

  const tc = timecode(p.playhead, fps);
  return (
    <main className="stage" aria-label="Video">
      {p.banner}
      <div className="video">
        <video ref={videoRef} src={p.src} preload="auto" muted playsInline onClick={toggle}
          onLoadedData={() => setReady(true)}
          onError={() => setVideoError("This video could not be played. The sample videos are H.265: open the app in Chrome, Edge or Safari, then Reload.")} />
        {!ready && !videoError && <div className="stage-msg">Loading video…</div>}
        {videoError && <div className="stage-msg error"><Glyph name="error" />{videoError}</div>}
        {spinner && ready && <div className="spinner" aria-label="Loading" />}
        {p.toast}
      </div>
      <div className="fbar">
        <button className="btn play" tabIndex={-1} onClick={toggle}>
          <svg className="gl" viewBox="0 0 16 16" aria-hidden="true">
            {paused ? <path d="M5 3.5v9l7.5-4.5z" /> : <path d="M5.5 3.5v9M10.5 3.5v9" />}
          </svg>
          {paused ? "Play" : "Pause"} <kbd>Space</kbd>
        </button>
        <span className="tc"><span className="lead">{tc.lead}</span>{tc.rest}</span>
        <span className="fr">frame <b>{formatFrame(p.playhead)}</b> / {formatFrame(p.doc.video.num_frames)}</span>
        {p.loop && <span className="loop-on">Loop on</span>}
        <span className="hint"><kbd>L</kbd> loop · <kbd>←</kbd><kbd>→</kbd> step · <kbd>+</kbd> insert · <kbd>I</kbd> idle</span>
      </div>
      <Lanes doc={p.doc} selected={p.selected} covered={covered} playhead={p.playhead} onSelect={p.onSelect} onSeek={seek} />
      <ZoomStrip doc={p.doc} view={p.view} selected={p.selected} covered={covered} playhead={p.playhead} fps={fps}
        lastFrameTime={lastFrameTime} onSelect={p.onSelect} onBounds={p.onBounds} onSeek={seek} />
    </main>
  );
});

function Lanes({ doc, selected, covered, playhead, onSelect, onSeek }: {
  doc: ReviewFile; selected: Segment | null; covered: ReadonlySet<string>; playhead: number;
  onSelect: (id: string) => void; onSeek: (frame: number) => void;
}) {
  const n = doc.video.num_frames;
  const pct = (f: number) => `${(f / n) * 100}%`;
  const lanes: [string, Segment[]][] = [
    ["Cycle + other", doc.segments.filter((s) => s.level === "cycle" || s.level === "other")],
    ["Episode", doc.segments.filter((s) => s.level === "episode")],
    ["Subtask", doc.segments.filter((s) => s.level === "subtask")],
  ];
  return (
    <>
      <div className="lanes">
        {lanes.map(([name, segs]) => (
          <div className="lane" key={name}>
            <span className="lname">{name}</span>
            {/* A click between blocks moves the playhead there; a click on a block selects it. */}
            <div className="track" onClick={(e) => {
              if ((e.target as HTMLElement).closest(".blk")) return;
              const rect = e.currentTarget.getBoundingClientRect();
              onSeek(Math.round(((e.clientX - rect.left) / rect.width) * n));
            }}>
              {paintOrder(segs, selected?.id ?? null, covered).map((s) => (
                <button key={s.id} className={`blk ${blockClass(s, selected?.id ?? null)}`} tabIndex={-1}
                  style={{ left: pct(s.start_frame), width: pct(s.end_frame - s.start_frame) }}
                  title={blockTitle(s)} aria-label={blockTitle(s)} onClick={() => onSelect(s.id)} />
              ))}
              <div className="ph" style={{ left: pct(playhead) }} />
            </div>
          </div>
        ))}
      </div>
      <div className="legend" aria-hidden="true">
        <span><i className="lp" />Pending</span><span><i className="la" />Approved</span>
        <span><i className="lr" />Rejected</span><span><i className="le" />Error</span><span><i className="li" />Idle</span>
        <span>Half height: other</span>
      </div>
    </>
  );
}

function ZoomStrip({ doc, view, selected, covered, playhead, fps, lastFrameTime, onSelect, onBounds, onSeek }: {
  doc: ReviewFile; view: View; selected: Segment | null; covered: ReadonlySet<string>; playhead: number; fps: number;
  lastFrameTime: number;
  onSelect: (id: string) => void; onBounds: (id: string, start: number, end: number) => void; onSeek: (frame: number) => void;
}) {
  const { from, to, level, anchor } = zoomWindow(doc, selected);
  const span = Math.max(1, to - from);
  const pct = (f: number) => `${((f - from) / span) * 100}%`;
  const stripRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const prevFrom = useRef(from);
  const [drag, setDrag] = useState<{ id: string; start: number; end: number; pushed: { id: string; start: number; end: number }[] } | null>(null);

  useLayoutEffect(() => {
    if (contentRef.current && from !== prevFrom.current) slide(contentRef.current, Math.sign(from - prevFrom.current));
    prevFrom.current = from;
  }, [from]);

  const selectedId = selected?.id ?? null;
  const blocks = paintOrder(doc.segments.filter((s) => s.level === level && s.end_frame > from && s.start_frame < to),
    selectedId, covered);
  const tickStep = span > 90 * fps ? 30 * fps : span > 30 * fps ? 10 * fps : 5 * fps;
  const ticks: number[] = [];
  const edge = span * 0.04; // a tick label centred closer than this to an edge would be cut off
  for (let f = Math.ceil(from / tickStep) * tickStep; f < to; f += tickStep) if (f - from > edge && to - f > edge) ticks.push(f);

  const frameAtX = (clientX: number) => {
    const rect = stripRef.current!.getBoundingClientRect();
    return Math.round(from + ((clientX - rect.left) / rect.width) * span);
  };

  // Drag an edge of the selected segment; the edit is sent on release and may be blocked (design D14).
  function startDrag(e: PointerEvent, seg: Segment, edge: "start" | "end") {
    e.stopPropagation();
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
    // The dragged edge pushes a touching neighbour, previewed live and stopped one frame short of swallowing it
    // (plan 2026-10-11 H5a); the server applies the same push on release.
    const shape = (clientX: number) => {
      const f = Math.min(doc.video.num_frames, Math.max(0, frameAtX(clientX)));
      const [start, end] = edge === "start" ? [Math.min(f, seg.end_frame - 1), seg.end_frame]
        : [seg.start_frame, Math.max(f, seg.start_frame + 1)];
      return pushPreview(doc, seg, start, end);
    };
    const move = (ev: globalThis.PointerEvent) => {
      const p = shape(ev.clientX);
      setDrag({ id: seg.id, start: p.start, end: p.end, pushed: p.neighbours });
    };
    const up = (ev: globalThis.PointerEvent) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      const { start, end } = shape(ev.clientX);
      setDrag(null);
      if (start !== seg.start_frame || end !== seg.end_frame) onBounds(seg.id, start, end);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  const handles = (seg: Segment) => (
    <>
      <span className="handle start" role="slider" aria-label="Drag start" aria-valuenow={seg.start_frame}
        onPointerDown={(e) => startDrag(e, seg, "start")} />
      <span className="handle end" role="slider" aria-label="Drag end" aria-valuenow={seg.end_frame}
        onPointerDown={(e) => startDrag(e, seg, "end")} />
    </>
  );
  const range = selected ? playRange(selected.start_frame, selected.end_frame, fps, doc.video.num_frames) : null;
  const anchorSelected = anchor && selected && anchor.id === selected.id && anchor.level !== level;
  // Crop guide (design DS-4): where a selected rejected block still overlaps live ones, following a drag.
  const shaped = selected && drag?.id === selected.id ? { ...selected, start_frame: drag.start, end_frame: drag.end } : selected;
  const guides = shaped?.level === level ? cropGuides(doc, shaped) : [];

  return (
    <div className="zoom" ref={stripRef} aria-label="Zoomed timeline"
      onClick={(e) => { if (!(e.target as HTMLElement).closest(".zblk, .anchor")) onSeek(frameAtX(e.clientX)); }}>
      <div ref={contentRef} className="zcontent">
        <div className="zruler">
          {ticks.map((f) => {
            const t = timecode(f, fps);
            return <span key={f} className="tick" style={{ left: pct(f) }}><span className="lead">{t.lead}</span>{t.rest.replace(/\.\d+$/, "")}</span>;
          })}
          {anchor && (
            <div className={`anchor${anchorSelected ? " sel" : ""}`} onClick={() => onSelect(anchor.id)}
              style={{ left: pct(drag?.id === anchor.id ? drag.start : anchor.start_frame),
                       width: pct(from + (drag?.id === anchor.id ? drag.end - drag.start : anchor.end_frame - anchor.start_frame)) }}>
              {anchorSelected && handles(anchor)}
            </div>
          )}
        </div>
        {blocks.map((s) => {
          const d = drag?.id === s.id ? drag : drag?.pushed.find((n) => n.id === s.id) ?? null;
          const start = d ? d.start : s.start_frame;
          const end = d ? d.end : s.end_frame;
          return (
            <div key={s.id} className={`zblk ${blockClass(s, selectedId)} ${zoomBlockKind(s, selectedId, covered)}`}
              onClick={() => onSelect(s.id)} title={blockTitle(s)}
              style={{ left: pct(start), width: pct(from + end - start) }}>
              <span className="zlab"><Glyph name={glyphFor(s.review.status, s.validation_error !== null)} title={STATUS_WORD[glyphFor(s.review.status, s.validation_error !== null)]} /><span className="mono">{view.labels[s.id]}</span>{s.idle && <span className="zidle">Idle</span>}</span>
              {selected?.id === s.id && handles(s)}
            </div>
          );
        })}
        {guides.map((g) => <div key={g.id} className="zguide" style={{ left: pct(g.start), width: pct(from + g.end - g.start) }} />)}
        {range && (
          <>
            <div className="pad" style={{ left: pct(range.from * fps), width: pct(from + selected!.start_frame - range.from * fps) }} />
            <div className="pad" style={{ left: pct(selected!.end_frame), width: pct(from + Math.min(range.to, lastFrameTime) * fps - selected!.end_frame) }} />
          </>
        )}
        <div className="zph" style={{ left: pct(playhead) }} />
      </div>
    </div>
  );
}
