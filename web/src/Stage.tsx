import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type MouseEvent, type PointerEvent,
  type ReactNode } from "react";
import { blockClass, blockTitle, cropGuides, hoverTitle, paintOrder, pushPreview, zoomBlockKind } from "./blocks";
import { formatFrame, frameAt, playRange, timecode, timeOf } from "./frames";
import { Glyph, glyphFor, STATUS_WORD } from "./Glyph";
import { slide } from "./motion";
import { followPlayhead, followReset, playSpan, scrollWindow, zoomWindow, type Follow } from "./nav";
import type { ReviewFile, Segment, View } from "./types";

export interface PlayerHandle {
  playSegment: (seg: Segment) => void;
  toggle: () => void;
  pause: () => void;
  step: (frames: number) => void;
  /** The frame on screen, or the one a step or seek is heading to before its seek settles. */
  frame: () => number | null;
  /** Make Space play [start, end) (the New subtask panel's draft), or play freely with null. Does not play. */
  setRange: (span: { id: string; start: number; end: number } | null) => void;
  seek: (frame: number) => void;
  /** Show a frame while an edge is dragged: paused, with seeks coalesced so a 4K H.265 video keeps up. */
  scrub: (frame: number) => void;
}

/** Where a right-click or double-click landed on the timeline, in frames and on screen. */
export interface TimelinePoint { level: Segment["level"]; frame: number; x: number; y: number }

interface Props {
  src: string;
  /** The episode's first frame in its video file: a packed LeRobot file holds many episodes. */
  startFrame: number;
  doc: ReviewFile;
  view: View;
  selected: Segment | null;
  loop: boolean;
  playhead: number;
  onPlayhead: (frame: number) => void;
  onSelect: (id: string) => void;
  /** Playback from outside the selection reached another segment: select it without playing it from its start. */
  onFollow: (id: string) => void;
  onBounds: (id: string, start: number, end: number) => void;
  /** A bounds edit on its way to the server: drawn and played at once (plan 2026-10-11 #2, F3). */
  pending: { id: string; start: number; end: number } | null;
  /** The New subtask panel, shown in place of the lanes and the zoom strip while it is open. */
  panel: ReactNode;
  onBlockMenu: (id: string, x: number, y: number) => void;
  onGap: (point: TimelinePoint) => void;
  banner: ReactNode;
  toast: ReactNode;
}

type FrameCallbackVideo = HTMLVideoElement & {
  requestVideoFrameCallback?: (cb: (now: number, meta: { mediaTime: number }) => void) => number;
  cancelVideoFrameCallback?: (handle: number) => void;
};

/** Press on a scrub surface: the frame under a pointer x, the frames it may reach, and for a playhead cap the frame
 *  it started from (a cap moves by the distance dragged, never to the press point). */
type ScrubStart = (e: PointerEvent<HTMLElement>, frameAtX: (clientX: number) => number, limits: [number, number],
  cap: number | null) => void;

export const Stage = forwardRef<PlayerHandle, Props>(function Stage(p, ref) {
  const videoRef = useRef<FrameCallbackVideo>(null);
  const rangeRef = useRef<{ id: string; from: number; to: number } | null>(null);
  const loopRef = useRef(p.loop);
  // The frame on screen. While playing, the decoder can run a frame ahead of what is presented, so
  // pausing snaps the player back to this frame, and stepping and [ ] count from it.
  const shownRef = useRef<number | null>(null);
  // The reviewer moved the playhead (a step or click-to-seek) since the segment last played or reached its end.
  const movedRef = useRef(false);
  // Playback started past the end of the New subtask panel's span, so it runs on instead of pausing there.
  const freeRef = useRef(false);
  // The newest frame asked for while a scrub seek was still running.
  const scrubRef = useRef<number | null>(null);
  const [paused, setPaused] = useState(true);
  const [ready, setReady] = useState(false);
  const [spinner, setSpinner] = useState(false);
  const [videoError, setVideoError] = useState<string | null>(null);
  // While the playhead is dragged, the caps, lines and frame counter follow the pointer; the video catches up.
  const [scrubFrame, setScrubFrame] = useState<number | null>(null);
  // Where the last click or drag in the lanes landed: the zoom strip goes there, even if it was scrolled away.
  const [jump, setJump] = useState<{ frame: number } | null>(null);
  const fps = p.doc.video.fps;
  const start = p.startFrame;
  // The episode's last frame. A packed file goes on into the next episode, so playback always stops here.
  const lastRef = useRef(0);
  lastRef.current = p.doc.video.num_frames - 1;
  const covered = useMemo(() => new Set(p.view.covered), [p.view.covered]);
  // The player handle keeps the functions of the render it was made in, so playback reads the latest props here.
  const propsRef = useRef(p);
  propsRef.current = p;

  loopRef.current = p.loop;

  // When the selected segment's bounds are edited, playback and replay follow the new range at once, and Space
  // replays the edited segment, as a click on its row does (plan 2026-10-11 #2, F4).
  const sel = p.selected;
  useEffect(() => {
    if (!sel || rangeRef.current?.id !== sel.id) return;
    rangeRef.current = { id: sel.id, ...playRange(sel.start_frame, sel.end_frame, fps, start) };
    movedRef.current = false;
    freeRef.current = false;
  }, [sel?.id, sel?.start_frame, sel?.end_frame, fps, start]);

  // Pause on the segment's last frame, checked on every presented frame. timeupdate is a coarse backup.
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    let handle = 0;
    const atEnd = (t: number) => {
      const r = rangeRef.current;
      if (v.paused) return;
      if ((!r || freeRef.current) && frameAt(t, fps, start) >= lastRef.current) return v.pause(); // the episode's end
      if (!r || freeRef.current || frameAt(t, fps, start) < frameAt(r.to, fps, start)) return; // before the last frame
      movedRef.current = false;
      if (loopRef.current) v.currentTime = r.from;
      else v.pause();
    };
    const show = (frame: number) => {
      const f = Math.min(frame, lastRef.current); // the coarse timeupdate backup can land past the episode's end
      shownRef.current = f;
      p.onPlayhead(f);
    };
    const onFrame = (_: number, meta: { mediaTime: number }) => {
      show(frameAt(meta.mediaTime, fps, start));
      atEnd(meta.mediaTime);
      if (!v.paused) handle = v.requestVideoFrameCallback!(onFrame);
    };
    const onPlay = () => {
      setPaused(false);
      if (v.requestVideoFrameCallback) handle = v.requestVideoFrameCallback(onFrame);
    };
    const onTime = () => {
      if (!v.requestVideoFrameCallback) {
        show(frameAt(v.currentTime, fps, start));
        atEnd(v.currentTime);
      }
    };
    const onSettled = () => {
      const next = scrubRef.current;
      if (next !== null && v.paused) {
        scrubRef.current = null;
        v.currentTime = timeOf(next, fps, start);
        return;
      }
      setSpinner(false);
      clearTimeout(spinTimer);
      if (v.paused) show(frameAt(v.currentTime, fps, start));
    };
    const onPause = () => {
      setPaused(true);
      const shown = shownRef.current;
      if (shown !== null && frameAt(v.currentTime, fps, start) !== shown) v.currentTime = timeOf(shown, fps, start);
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
  }, [fps, start, p.onPlayhead]);

  /** Playback starting at frame f outside the span it would play plays what is under the playhead, as a click there
   *  would: the block of the selection's level, which becomes the selection, to its own end, or the gap there
   *  (QA 2026-12-19). Not while the New subtask panel marks a span, nor with nothing selected. Whether it did. */
  function playFrom(f: number): boolean {
    const r = rangeRef.current, q = propsRef.current;
    if (!r || !q.selected || q.panel) return false;
    if (frameAt(r.from, fps, start) <= f && f <= frameAt(r.to, fps, start)) return false;
    const span = playSpan(q.doc, new Set(q.view.covered), q.selected.id, q.selected.level, f);
    rangeRef.current = { id: span.seg?.id ?? "gap", ...playRange(span.start, span.end, fps, start) };
    freeRef.current = false;
    if (span.seg) q.onFollow(span.seg.id);
    return true;
  }

  // Space, the play button and a click on the video. At the segment's end Space replays the segment; after a step
  // or click-to-seek it plays from the playhead, to the segment's end inside it, and from outside it what is there.
  function toggle() {
    const v = videoRef.current;
    const r = rangeRef.current;
    if (!v) return;
    if (!v.paused) return v.pause();
    const past = r !== null && v.currentTime >= r.to - 0.5 / fps;
    if (r && !movedRef.current && (past || v.currentTime < r.from)) {
      v.currentTime = r.from;
      freeRef.current = false;
    } else if (!playFrom(shownRef.current ?? frameAt(v.currentTime, fps, start))) {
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
    scrubRef.current = null;
    v.currentTime = timeOf(target, fps, start);
  }

  function scrub(frame: number) {
    const v = videoRef.current;
    if (!v) return;
    v.pause();
    const target = Math.min(p.doc.video.num_frames - 1, Math.max(0, frame));
    movedRef.current = true;
    shownRef.current = target;
    if (v.seeking) scrubRef.current = target;
    else v.currentTime = timeOf(target, fps, start);
  }

  /** Move the playhead from the timeline, keeping the video playing or paused as it was (plan 2026-10-12 #1, gate T1).
   *  Playing on inside the segment still pauses on its last frame; outside it, what is there plays (playFrom). The
   *  seek is direct, so a scrub seek still running is dropped. */
  function land(frame: number, resume: boolean) {
    const v = videoRef.current;
    if (!v) return;
    if (!resume) return seek(frame);
    const target = Math.min(p.doc.video.num_frames - 1, Math.max(0, frame));
    movedRef.current = true;
    shownRef.current = target;
    scrubRef.current = null;
    v.currentTime = timeOf(target, fps, start);
    if (!playFrom(target)) {
      const r = rangeRef.current;
      freeRef.current = r !== null && v.currentTime >= r.to - 0.5 / fps;
    }
    if (v.paused) void v.play().catch(() => {});
  }

  /** A press on a scrub surface (plan 2026-10-12 #1). Under 3 px of movement it is a click: the playhead moves to the
   *  press point (a cap stays put). From 3 px it is a drag: the video shows the frame under the pointer, paused, and
   *  on release goes on playing or stays paused as before the press. Right-clicks and Ctrl+clicks (a right-click on a
   *  Mac) are left to the timeline menus. */
  const startScrub = (lanes: boolean): ScrubStart => (e, frameAtX, [lo, hi], cap) => {
    const v = videoRef.current;
    if (!v || e.button !== 0 || e.ctrlKey) return;
    const el = e.currentTarget, x0 = e.clientX, playing = !v.paused;
    const at = (x: number) => Math.min(hi, Math.max(lo, cap === null ? frameAtX(x) : cap + frameAtX(x) - frameAtX(x0)));
    let dragging = false;
    const move = (ev: globalThis.PointerEvent) => {
      if (!dragging && Math.abs(ev.clientX - x0) < 3) return;
      if (!dragging) el.setPointerCapture(e.pointerId);
      dragging = true;
      const f = at(ev.clientX);
      setScrubFrame(f);
      scrub(f);
    };
    const up = (ev: globalThis.PointerEvent) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      if (!dragging && cap !== null) return;
      const f = at(dragging ? ev.clientX : x0);
      if (dragging) {
        p.onPlayhead(f); // in the same render as the scrub frame goes, so the caps do not jump back
        setScrubFrame(null);
      }
      if (lanes) setJump({ frame: f });
      land(f, playing);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  };

  useImperativeHandle(ref, () => ({
    playSegment(seg) {
      const v = videoRef.current;
      if (!v) return;
      rangeRef.current = { id: seg.id, ...playRange(seg.start_frame, seg.end_frame, fps, start) };
      movedRef.current = false;
      freeRef.current = false;
      // The frame being sought is the one on screen from now on: a pause before it is presented must not snap
      // back to the previous segment's frame (plan 2026-10-11 #2, F2).
      shownRef.current = seg.start_frame;
      scrubRef.current = null;
      v.currentTime = rangeRef.current.from;
      void v.play().catch(() => {});
    },
    pause: () => videoRef.current?.pause(),
    toggle,
    step(frames) {
      const v = videoRef.current;
      if (v) seek((shownRef.current ?? frameAt(v.currentTime, fps, start)) + frames);
    },
    frame: () => shownRef.current,
    setRange(span) {
      rangeRef.current = span && { id: span.id, ...playRange(span.start, span.end, fps, start) };
      movedRef.current = false;
      freeRef.current = false;
    },
    seek,
    scrub,
  }), [fps, start, p.doc.video.num_frames]);

  const playhead = scrubFrame ?? p.playhead;
  const tc = timecode(playhead, fps);
  return (
    <main className="stage" aria-label="Video">
      {p.banner}
      <div className="video">
        {/* The media fragment opens the file at the episode's first frame, not at another episode's. */}
        <video ref={videoRef} src={`${p.src}#t=${timeOf(0, fps, start).toFixed(4)}`} preload="auto" muted playsInline
          onClick={toggle}
          onLoadedData={() => setReady(true)}
          onError={() => setVideoError("This video could not be played: its file is missing, or this browser can't decode its codec (for example AV1 or H.265). Check the file or try another browser, then Reload.")} />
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
        <span className="fr">frame <b>{formatFrame(playhead)}</b> / {formatFrame(p.doc.video.num_frames)}</span>
        {p.loop && <span className="loop-on">Loop on</span>}
        <span className="hint"><kbd>L</kbd> loop · <kbd>←</kbd><kbd>→</kbd> step · <kbd>+</kbd> new step · <kbd>I</kbd> idle</span>
      </div>
      {p.panel ?? (
        <>
          <Lanes doc={p.doc} view={p.view} selected={p.selected} covered={covered} playhead={playhead} onSelect={p.onSelect}
            onScrubStart={startScrub(true)} onBlockMenu={p.onBlockMenu} onGap={p.onGap} />
          <ZoomStrip doc={p.doc} view={p.view} selected={p.selected} covered={covered} playhead={playhead} fps={fps}
            pending={p.pending} onSelect={p.onSelect} onBounds={p.onBounds} onScrub={scrub}
            onScrubStart={startScrub(false)} scrubbing={scrubFrame !== null} jump={jump}
            onBlockMenu={p.onBlockMenu} onGap={p.onGap} />
        </>
      )}
    </main>
  );
});

/** The id of the timeline block under a press, if any. */
const blockAt = (e: { target: EventTarget }) => (e.target as HTMLElement).closest<HTMLElement>("[data-seg]")?.dataset.seg;

/** A right-click on a block opens its row menu; a right-click or double-click between blocks opens the gap menu
 *  (plan 2026-10-11 #3). A two-finger click on a Mac trackpad is a right-click. */
function timelineMenus(level: Segment["level"], toFrame: (share: number) => number,
  onBlockMenu: (id: string, x: number, y: number) => void, onGap: (point: TimelinePoint) => void) {
  const gap = (e: MouseEvent<HTMLElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    onGap({ level, frame: toFrame((e.clientX - rect.left) / rect.width), x: e.clientX, y: e.clientY });
  };
  return {
    onContextMenu: (e: MouseEvent<HTMLElement>) => {
      e.preventDefault();
      const id = blockAt(e);
      if (id) onBlockMenu(id, e.clientX, e.clientY);
      else gap(e);
    },
    onDoubleClick: (e: MouseEvent<HTMLElement>) => {
      if (!blockAt(e)) gap(e);
    },
  };
}

function Lanes({ doc, view, selected, covered, playhead, onSelect, onScrubStart, onBlockMenu, onGap }: {
  doc: ReviewFile; view: View; selected: Segment | null; covered: ReadonlySet<string>; playhead: number;
  onSelect: (id: string) => void; onScrubStart: ScrubStart;
  onBlockMenu: (id: string, x: number, y: number) => void; onGap: (point: TimelinePoint) => void;
}) {
  const n = doc.video.num_frames;
  const pct = (f: number) => `${(f / n) * 100}%`;
  const selectedId = selected?.id ?? null;
  // A press between blocks, inside the selected block or on the cap scrubs the playhead over the whole video
  // (plan 2026-10-12 #1); a press on another block leaves its click to select it.
  const press = (e: PointerEvent<HTMLDivElement>) => {
    const hit = blockAt(e);
    if (hit && hit !== selectedId) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const onCap = (e.target as HTMLElement).classList.contains("phcap");
    onScrubStart(e, (x) => Math.round(((x - rect.left) / rect.width) * n), [0, n - 1], onCap ? playhead : null);
  };
  // A gap in the first lane is outside every cycle, where a cycle or an other segment goes.
  const lanes: [string, Segment["level"], Segment[]][] = [
    ["Cycle + other", "cycle", doc.segments.filter((s) => s.level === "cycle" || s.level === "other")],
    ["Episode", "episode", doc.segments.filter((s) => s.level === "episode")],
    ["Subtask", "subtask", doc.segments.filter((s) => s.level === "subtask")],
  ];
  return (
    <>
      <div className="lanes">
        {lanes.map(([name, level, segs], i) => (
          <div className="lane" key={name}>
            <span className="lname">{name}</span>
            {/* A click on another block selects it and plays it; a click on the selected one only moves the playhead. */}
            <div className="track" onPointerDown={press}
              {...timelineMenus(level, (share) => Math.floor(share * n), onBlockMenu, onGap)}>
              {paintOrder(segs, selectedId, covered).map((s) => (
                <button key={s.id} className={`blk ${blockClass(s, selectedId)}`} tabIndex={-1} data-seg={s.id}
                  style={{ left: pct(s.start_frame), width: pct(s.end_frame - s.start_frame) }}
                  title={hoverTitle(view, s)} aria-label={blockTitle(s)} onClick={() => s.id !== selectedId && onSelect(s.id)} />
              ))}
              <div className="ph" style={{ left: pct(playhead) }} />
              {i === 0 && <span className="phcap" style={{ left: pct(playhead) }} title="Drag to move the playhead" />}
            </div>
          </div>
        ))}
      </div>
      <div className="legend" aria-hidden="true">
        <span><i className="lp" />Pending</span><span><i className="la" />Approved</span>
        <span><i className="lr" />Rejected</span><span><i className="le" />Error</span><span><i className="li" />Idle</span><span><i className="lf" />Failed</span>
        <span>Half height: other</span>
      </div>
    </>
  );
}

function ZoomStrip({ doc, view, selected, covered, playhead, fps, pending, onSelect, onBounds, onScrub, onScrubStart, scrubbing,
  jump, onBlockMenu, onGap }: {
  doc: ReviewFile; view: View; selected: Segment | null; covered: ReadonlySet<string>; playhead: number; fps: number;
  pending: { id: string; start: number; end: number } | null;
  onSelect: (id: string) => void; onBounds: (id: string, start: number, end: number) => void;
  onScrub: (frame: number) => void; onScrubStart: ScrubStart; scrubbing: boolean; jump: { frame: number } | null;
  onBlockMenu: (id: string, x: number, y: number) => void; onGap: (point: TimelinePoint) => void;
}) {
  const n = doc.video.num_frames;
  const base = zoomWindow(doc, selected);
  const { level, anchor } = base;
  const stripRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<{ id: string; start: number; end: number; pushed: { id: string; start: number; end: number }[] } | null>(null);
  // The strip shows the selection's window until the playhead leaves it or the reviewer scrolls (plan 2026-10-12 #4,
  // #5). Nothing moves it while a drag holds it, so the frame under the pointer stays put.
  const [follow, setFollow] = useState<Follow>(() => followReset(base, playhead));
  const frozen = scrubbing || drag !== null;
  useLayoutEffect(() => setFollow(followReset(base, playhead)), [selected?.id, base.from, base.to]);
  useLayoutEffect(() => {
    if (!frozen) setFollow((f) => followPlayhead(f, base, playhead, n));
  }, [playhead, frozen]);
  useLayoutEffect(() => {
    if (jump) setFollow((f) => followPlayhead({ ...f, armed: true }, base, jump.frame, n));
  }, [jump]);
  const { from, to } = follow.page ?? base;
  const span = Math.max(1, to - from);
  const pct = (f: number) => `${((f - from) / span) * 100}%`;

  // A wheel or a sideways trackpad swipe scrolls the strip along the video, one pixel of travel per pixel of strip.
  // The listener is not passive, so a swipe never goes back a page in the browser.
  const scrolled = useRef(false);
  const onWheel = useRef<(e: WheelEvent) => void>(() => {});
  onWheel.current = (e) => {
    const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    const width = stripRef.current?.clientWidth;
    if (!d || !width) return;
    e.preventDefault();
    if (frozen) return;
    const px = e.deltaMode === 1 ? d * 16 : e.deltaMode === 2 ? d * width : d;
    const next = scrollWindow(follow, base, Math.round((px / width) * span), playhead, n);
    if (next === follow) return;
    scrolled.current = true;
    setFollow(next);
  };
  useEffect(() => {
    const el = stripRef.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => onWheel.current(e);
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, []);

  // A new window slides in from the side it moved toward; a scroll moves with the fingers, so it does not slide.
  const prevFrom = useRef(from);
  useLayoutEffect(() => {
    if (contentRef.current && from !== prevFrom.current && !scrolled.current) slide(contentRef.current, Math.sign(from - prevFrom.current));
    scrolled.current = false;
    prevFrom.current = from;
  }, [from]);

  const selectedId = selected?.id ?? null;
  const blocks = paintOrder(doc.segments.filter((s) => s.level === level && s.end_frame > from && s.start_frame < to),
    selectedId, covered);
  const tickStep = span > 90 * fps ? 30 * fps : span > 30 * fps ? 10 * fps : 5 * fps;
  const ticks: number[] = [];
  const edge = span * 0.04; // a tick label centred closer than this to an edge would be cut off
  for (let f = Math.ceil(from / tickStep) * tickStep; f < to; f += tickStep) if (f - from > edge && to - f > edge) ticks.push(f);

  // Every drag in the strip stays inside its window, so the strip never pages away under the pointer.
  const frameAtX = (clientX: number) => {
    const rect = stripRef.current!.getBoundingClientRect();
    return Math.min(to, Math.max(from, Math.round(from + ((clientX - rect.left) / rect.width) * span)));
  };

  // Drag an edge of the selected segment; the edit is sent on release and may be blocked (design D14).
  function startDrag(e: PointerEvent, seg: Segment, edge: "start" | "end") {
    e.stopPropagation();
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
    // The dragged edge pushes a touching neighbour, previewed live and stopped one frame short of swallowing it
    // (plan 2026-10-11 H5a); the server applies the same push on release.
    const shape = (clientX: number) => {
      const f = frameAtX(clientX);
      const [start, end] = edge === "start" ? [Math.min(f, seg.end_frame - 1), seg.end_frame]
        : [seg.start_frame, Math.max(f, seg.start_frame + 1)];
      return pushPreview(doc, seg, start, end);
    };
    const move = (ev: globalThis.PointerEvent) => {
      const p = shape(ev.clientX);
      setDrag({ id: seg.id, start: p.start, end: p.end, pushed: p.neighbours });
      onScrub(edge === "start" ? p.start : p.end - 1); // the video shows the frame at the dragged edge (F5)
    };
    const up = (ev: globalThis.PointerEvent) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      const { start, end } = shape(ev.clientX);
      setDrag(null); // the click that follows lands on the selected block, which ignores it (no replay, F1)
      if (start !== seg.start_frame || end !== seg.end_frame) onBounds(seg.id, start, end);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  // A press on the ruler, between blocks, inside the selected block or on the cap scrubs the playhead inside the
  // window (plan 2026-10-12 #1); a press on another block leaves its click to select it.
  const press = (e: PointerEvent<HTMLDivElement>) => {
    const hit = blockAt(e);
    if (hit && hit !== selectedId) return;
    const onCap = (e.target as HTMLElement).classList.contains("phcap");
    onScrubStart(e, frameAtX, [from, to - 1], onCap ? playhead : null);
  };

  const handles = (seg: Segment) => (
    <>
      <span className="handle start" role="slider" aria-label="Drag start" aria-valuenow={seg.start_frame}
        onPointerDown={(e) => startDrag(e, seg, "start")} />
      <span className="handle end" role="slider" aria-label="Drag end" aria-valuenow={seg.end_frame}
        onPointerDown={(e) => startDrag(e, seg, "end")} />
    </>
  );
  // Until the server answers a bounds edit, draw it as it was dropped, pushed neighbours included (F3).
  const sent = pending && doc.segments.find((s) => s.id === pending.id);
  const shown = drag ?? (sent && pending
    ? { id: pending.id, start: pending.start, end: pending.end, pushed: pushPreview(doc, sent, pending.start, pending.end).neighbours }
    : null);
  const anchorSelected = anchor && selected && anchor.id === selected.id && anchor.level !== level;
  // Crop guide (design DS-4): where a selected rejected block still overlaps live ones, following a drag.
  const shaped = selected && shown?.id === selected.id ? { ...selected, start_frame: shown.start, end_frame: shown.end } : selected;
  const guides = shaped?.level === level ? cropGuides(doc, shaped) : [];

  return (
    <div className="zoom" ref={stripRef} aria-label="Zoomed timeline" onPointerDown={press}
      {...timelineMenus(level, (share) => Math.floor(from + share * span), onBlockMenu, onGap)}>
      <div ref={contentRef} className="zcontent">
        <div className="zruler">
          {ticks.map((f) => {
            const t = timecode(f, fps);
            return <span key={f} className="tick" style={{ left: pct(f) }}><span className="lead">{t.lead}</span>{t.rest.replace(/\.\d+$/, "")}</span>;
          })}
          {anchor && (
            <div className={`anchor${anchorSelected ? " sel" : ""}`} onClick={() => anchor.id !== selectedId && onSelect(anchor.id)}
              data-seg={anchor.id} title={hoverTitle(view, anchor)}
              style={{ left: pct(shown?.id === anchor.id ? shown.start : anchor.start_frame),
                       width: pct(from + (shown?.id === anchor.id ? shown.end - shown.start : anchor.end_frame - anchor.start_frame)) }}>
              {anchorSelected && handles(anchor)}
            </div>
          )}
        </div>
        {blocks.map((s) => {
          const d = shown?.id === s.id ? shown : shown?.pushed.find((n) => n.id === s.id) ?? null;
          const start = d ? d.start : s.start_frame;
          const end = d ? d.end : s.end_frame;
          return (
            <div key={s.id} className={`zblk ${blockClass(s, selectedId)} ${zoomBlockKind(s, selectedId, covered)}`}
              onClick={() => s.id !== selectedId && onSelect(s.id)} title={hoverTitle(view, s)} data-seg={s.id}
              style={{ left: pct(start), width: pct(from + end - start) }}>
              <span className="zlab"><Glyph name={glyphFor(s.review.status, s.validation_error !== null)} title={STATUS_WORD[glyphFor(s.review.status, s.validation_error !== null)]} /><span className="mono">{view.labels[s.id]}</span>{s.idle && <span className="zidle">Idle</span>}{s.outcome === "failed" && <span className="zfail">Failed</span>}</span>
              {selected?.id === s.id && handles(s)}
            </div>
          );
        })}
        {guides.map((g) => <div key={g.id} className="zguide" style={{ left: pct(g.start), width: pct(from + g.end - g.start) }} />)}
        <div className="zph" style={{ left: pct(playhead) }} />
        <span className="phcap zcap" style={{ left: pct(playhead) }} title="Drag to move the playhead" />
      </div>
    </div>
  );
}
