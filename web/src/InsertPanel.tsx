// The New subtask panel (plan 2026-10-11 #1): it opens in place of the lanes and the zoom strip, shows the step
// before and the step after, and lets the reviewer mark the new step's span with [ ] or a drag while the video
// above follows. Nothing changes until "Add subtask": then one edit adds the step and trims what it covers.
import { forwardRef, Fragment, useImperativeHandle, useRef, type PointerEvent } from "react";
import { blockClass, hoverTitle, zoomBlockKind } from "./blocks";
import { formatFrame, timecode } from "./frames";
import { Glyph, glyphFor, STATUS_WORD } from "./Glyph";
import { comboProps, NameList, useNameList } from "./NameList";
import { draftEffects, type Draft, type PanelContext } from "./nav";
import type { ReviewFile, Segment, View } from "./types";

export interface InsertPanelHandle {
  focus: () => void;
  focusText: () => void;
}

interface Props {
  doc: ReviewFile;
  view: View;
  ctx: PanelContext;
  draft: Draft;
  text: string;
  error: string | null;
  busy: boolean;
  title: string; // "New subtask in Episode 1.2"
  playhead: number;
  onDraft: (draft: Draft) => void;
  onText: (text: string) => void;
  onAdd: () => void;
  onCancel: () => void;
  onSeek: (frame: number) => void;
  onScrub: (frame: number) => void;
  names: { here: string[]; task: [string, number][] } | null; // the name list, for a new subtask only (eng D24)
}

const NO_NAMES: [string, number][] = [];
const NO_HERE: string[] = [];

const seconds = (frames: number, fps: number) => `${(frames / fps).toFixed(2)} s`;
const f = (frame: number) => `f${formatFrame(frame)}`;

export const InsertPanel = forwardRef<InsertPanelHandle, Props>(function InsertPanel(p, ref) {
  const rootRef = useRef<HTMLElement>(null);
  const textRef = useRef<HTMLInputElement>(null);
  const stripRef = useRef<HTMLDivElement>(null);
  // A pick fills the field; Add stays its own step (design D30).
  const pickName = (name: string) => { p.onText(name); names.close(); };
  const names = useNameList({ here: p.names?.here ?? NO_HERE, task: p.names?.task ?? NO_NAMES, text: p.text, saved: "",
    onPick: pickName });
  useImperativeHandle(ref, () => ({
    focus: () => rootRef.current?.focus(),
    focusText: () => { textRef.current?.focus(); names.open(); }, // E opens the name list (design D28)
  }));

  const { ctx, draft, doc } = p;
  const fps = doc.video.fps;
  const span = Math.max(1, ctx.to - ctx.from);
  const pct = (frame: number) => `${((frame - ctx.from) / span) * 100}%`;
  const width = (a: number, b: number) => `${((b - a) / span) * 100}%`;
  const marked = draft.start !== null && draft.end !== null;
  const effects = marked ? draftEffects(doc, ctx.level, draft.start!, draft.end!) : { shapes: {}, cuts: [], leftover: null };
  const covered = new Set(p.view.covered);
  const blocks = doc.segments.filter((s) => s.level === ctx.level && !covered.has(s.id)
    && s.end_frame > ctx.from && s.start_frame < ctx.to);
  const label = (s: Segment) => p.view.labels[s.id] || s.id;

  const frameAtX = (clientX: number) => {
    const rect = stripRef.current!.getBoundingClientRect();
    return Math.min(ctx.to - 1, Math.max(ctx.from, Math.floor(ctx.from + ((clientX - rect.left) / rect.width) * span)));
  };

  // A drag on a handle moves that edge; a drag elsewhere marks a new span; a click moves the playhead. Edges stop
  // where a neighbour would lose its last frame, and the video shows the frame under the pointer.
  function onPointerDown(e: PointerEvent<HTMLDivElement>) {
    if (p.busy || e.button !== 0) return;
    const edge = (e.target as HTMLElement).dataset.edge as "start" | "end" | undefined;
    const anchor = frameAtX(e.clientX);
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
    let moved = false;
    const shape = (x: number): Draft => {
      const at = frameAtX(x);
      if (edge === "start") return { start: Math.max(ctx.min, Math.min(at, draft.end! - 1)), end: draft.end };
      if (edge === "end") return { start: draft.start, end: Math.min(ctx.max, Math.max(at + 1, draft.start! + 1)) };
      const [a, b] = at < anchor ? [at, anchor] : [anchor, at];
      const painted = { start: Math.max(ctx.min, a), end: Math.min(ctx.max, b + 1) };
      return painted.end > painted.start ? painted : draft; // a drag only over frames a neighbour must keep marks nothing
    };
    const move = (ev: globalThis.PointerEvent) => {
      if (!moved && Math.abs(frameAtX(ev.clientX) - anchor) < 1) return;
      moved = true;
      const d = shape(ev.clientX);
      p.onDraft(d);
      p.onScrub(edge === "start" ? d.start! : edge === "end" ? d.end! - 1 : frameAtX(ev.clientX));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      if (!moved) p.onSeek(anchor);
      rootRef.current?.focus();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  const cutText = effects.cuts
    .map((c) => `${seconds(c.frames, fps)} from ${label(doc.segments.find((s) => s.id === c.id)!)}`).join(" · ");
  const ticks: number[] = [];
  const step = span > 30 * fps ? 10 * fps : span > 10 * fps ? 5 * fps : fps;
  for (let t = Math.ceil(ctx.from / step) * step; t < ctx.to; t += step) if (t - ctx.from > span * 0.05 && ctx.to - t > span * 0.05) ticks.push(t);

  return (
    <section className="ipanel" role="dialog" aria-label={p.title} tabIndex={-1} ref={rootRef}>
      <div className="ip-head">
        <h2>{p.title}</h2>
        <button type="button" className="btn ghost" onClick={p.onCancel}>Cancel <kbd>Esc</kbd></button>
      </div>
      <div className="zoom ip-strip" ref={stripRef} onPointerDown={onPointerDown} aria-hidden="true">
        <div className="zruler">
          {ticks.map((t) => {
            const tc = timecode(t, fps);
            return <span key={t} className="tick" style={{ left: pct(t) }}><span className="lead">{tc.lead}</span>{tc.rest.replace(/\.\d+$/, "")}</span>;
          })}
        </div>
        {/* Each neighbour is drawn at the span it keeps, labelled there; the part the new step takes is dimmed. */}
        {blocks.map((s) => {
          const [start, end] = effects.shapes[s.id] ?? [s.start_frame, s.end_frame];
          const cut: [number, number] | null = !effects.shapes[s.id] ? null
            : start === s.start_frame ? [end, s.end_frame] : [s.start_frame, start];
          const glyph = glyphFor(s.review.status, s.validation_error !== null);
          const at = (a: number, b: number) => ({ left: pct(Math.max(a, ctx.from)), width: width(Math.max(a, ctx.from), Math.min(b, ctx.to)) });
          return (
            <Fragment key={s.id}>
              <div className={`zblk ${blockClass(s, null)} ${zoomBlockKind(s, null, covered)}`} title={hoverTitle(p.view, s)} style={at(start, end)}>
                <span className="zlab"><Glyph name={glyph} title={STATUS_WORD[glyph]} /><span className="mono">{label(s)}</span></span>
              </div>
              {cut && <div className={`zblk ${blockClass(s, null)} ip-cut`} style={at(cut[0], cut[1])} />}
            </Fragment>
          );
        })}
        {marked ? (
          <div className="zblk pending sel ip-draft" style={{ left: pct(draft.start!), width: width(draft.start!, draft.end!) }}>
            <span className="zlab"><span>New</span></span>
            <span className="handle start" data-edge="start" />
            <span className="handle end" data-edge="end" />
          </div>
        ) : (draft.start ?? draft.end) !== null && (
          <div className="ip-mark" style={{ left: pct(draft.start ?? draft.end!) }} />
        )}
        <div className="zph" style={{ left: pct(Math.min(ctx.to, Math.max(ctx.from, p.playhead))) }} />
      </div>
      <div className="ip-row ip-facts" aria-live="polite">
        {marked ? (
          <>
            <span>Start <b className="mono">{f(draft.start!)}</b></span>
            <span>End <b className="mono">{f(draft.end!)}</b></span>
            <span className="mono">{seconds(draft.end! - draft.start!, fps)}</span>
            {cutText && <span className="meta">Cuts {cutText}</span>}
            {effects.leftover && <span className="meta">{f(effects.leftover[0])}–{f(effects.leftover[1])} will have no step</span>}
          </>
        ) : (
          <span className="meta">
            {draft.start !== null ? `Start ${f(draft.start)}. Now ] after its last frame.`
              : draft.end !== null ? `End ${f(draft.end)}. Now [ on its first frame.`
              : "Mark the new step: [ on its first frame, ] after its last, or drag across the strip."}
          </span>
        )}
      </div>
      {p.error && <div className="msg err" role="alert"><Glyph name="error" /><span>{p.error}</span></div>}
      <div className="ip-row">
        <input ref={textRef} className="ip-desc" value={p.text} placeholder="Describe the new step (E)" aria-label="Description"
          disabled={p.busy} {...(p.names ? comboProps(names, "ip-names") : {})}
          onChange={(e) => { p.onText(e.target.value); names.open(); }} onMouseDown={names.open} onBlur={names.close}
          onKeyDown={(e) => {
            if (names.onKeyDown(e)) return; // ↑/↓, Enter on a highlighted name, the first Esc (design D29, D31)
            if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); p.onAdd(); }
            else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); rootRef.current?.focus(); }
          }} />
        <button type="button" className="btn primary" aria-disabled={!marked || p.busy || undefined}
          title={marked ? undefined : "Mark the new step first"} onClick={p.onAdd}>
          {p.busy ? "Adding…" : <>Add {ctx.level === "subtask" ? "subtask" : "segment"} <kbd>⏎</kbd></>}
        </button>
        {p.names && <NameList list={names} listId="ip-names" field={textRef} maxWidth={480} onPick={pickName} />}
      </div>
      <p className="ip-hint"><kbd>[</kbd> start · <kbd>]</kbd> end · <kbd>Space</kbd> plays it · <kbd>←</kbd><kbd>→</kbd> step · <kbd>E</kbd> describe</p>
    </section>
  );
});
