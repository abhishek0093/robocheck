import { forwardRef, Fragment, useEffect, useImperativeHandle, useRef, useState } from "react";
import { nextSibling, PUSH_LEVELS, restoreHint, segmentName } from "./blocks";
import { formatFrame } from "./frames";
import { Glyph, STATUS_WORD } from "./Glyph";
import { mistakeText } from "./mistakes";
import { comboProps, NameList, useNameList } from "./NameList";
import { ancestors } from "./nav";
import { LEVEL_NAMES, type ReviewFile, type Segment, type View } from "./types";

export interface EditorHandle {
  focusText: (openNames?: boolean) => void; // openNames: E opens the name list; focus the app moves there does not
  focusComment: () => void;
  commitText: () => void;
  mistakeButton: () => HTMLButtonElement | null;
}

interface Props {
  doc: ReviewFile;
  view: View;
  seg: Segment | null;
  disabled: boolean;
  blocked: string | null;
  onStatus: (status: "approved" | "rejected" | "pending") => void;
  onText: (text: string) => void;
  onComment: (text: string) => void;
  onSetStart: () => void;
  onSetEnd: () => void;
  onSpanIdle: () => void;
  onAdd: (side: "after" | "before") => void;
  onMerge: () => void;
  onDelete: () => void;
  onToggleFailed: () => void;
  onMistake: () => void;
  locked: boolean; // the dataset sets the episode's frames and task name (reviews.apply_edit refuses changes)
  names: { here: string[]; task: [string, number][] }; // the name list's names (eng D24/D25)
}

const NO_NAMES: [string, number][] = [];
const NO_HERE: string[] = [];

const OUTCOME_WORD = { success: "Success", failed: "Failed attempt" } as const;

export const Editor = forwardRef<EditorHandle, Props>(function Editor(p, ref) {
  const textRef = useRef<HTMLTextAreaElement>(null);
  const commentRef = useRef<HTMLInputElement>(null);
  const mistakeRef = useRef<HTMLButtonElement>(null);
  const [draft, setDraft] = useState(p.seg?.text ?? "");
  const [comment, setComment] = useState("");

  useEffect(() => setDraft(p.seg?.text ?? ""), [p.seg?.id, p.seg?.text]);
  useEffect(() => setComment(""), [p.seg?.id]);

  /** Send the description as typed, if it changed: on blur, on Enter, and before a save (⌘S while typing). */
  function commitText() {
    if (p.seg && draft !== p.seg.text) p.onText(draft);
  }

  // A pick from the name list saves that name at once and leaves the box: one edit, one ⌘Z; the blur it causes must
  // not first save the half-typed text (design D30). Picking the current name changes nothing.
  const skipCommit = useRef(false);
  function pickName(name: string) {
    if (!p.seg) return;
    setDraft(name);
    if (name !== p.seg.text) p.onText(name);
    skipCommit.current = true;
    textRef.current?.blur();
    skipCommit.current = false;
  }
  // Only a subtask's name gets the list; the episode's task name is locked by the dataset.
  const naming = p.seg?.level === "subtask";
  const names = useNameList({ here: naming ? p.names.here : NO_HERE, task: naming ? p.names.task : NO_NAMES,
    text: draft, saved: p.seg?.text ?? "", onPick: pickName });

  // No dependency list: the handle is rebuilt every render, so commitText always sees the current draft.
  useImperativeHandle(ref, () => ({
    focusText: (openNames = false) => { // only E or a click opens the name list (design D28)
      textRef.current?.focus();
      if (openNames) names.open();
    },
    focusComment: () => commentRef.current?.focus(),
    commitText,
    mistakeButton: () => mistakeRef.current,
  }));

  if (!p.seg) {
    return <aside className="editor" aria-label="Selected segment"><p className="meta">Select a segment in the outline or the lanes.</p></aside>;
  }
  const s = p.seg;
  const label = p.view.labels[s.id];
  const edited = p.view.edited[s.id];
  const original = s.review.original;
  const chain = ancestors(p.doc, s.id);
  const fps = p.doc.video.fps;
  const [done, total] = p.view.children[s.id] ?? [0, 0];
  const pending = s.review.status === "pending";
  // "Rejected · overlaps Subtask 2.3.4 · crop this one, then A": the status word, then the way back.
  const [word, ...hint] = s.review.status === "rejected" ? restoreHint(p.doc, p.view, s).split(" · ") : [STATUS_WORD[s.review.status]];
  const structural = s.review.status !== "rejected" && PUSH_LEVELS.has(s.level);
  const next = structural ? nextSibling(p.doc, s) : null;
  const parent = s.parent_id ? p.doc.segments.find((x) => x.id === s.parent_id) : undefined;
  const fixed = p.locked && s.level === "episode";
  const fixedWhy = fixed ? "Set by the dataset" : undefined;
  const parentName = parent ? segmentName(p.view, parent) : "its episode";
  // One line per status in plain words (plan 2026-10-11 G).
  const meaning = s.idle ? "A pause, not a step: export skips it."
    : s.review.deleted ? "Not a real step; kept for model scoring, not exported."
    : s.review.status === "rejected" ? "Wrong as given; kept for model scoring, not exported."
    : s.review.status === "pending" ? "Not decided yet."
    : s.level === "subtask" ? (parent?.review.status === "approved" ? `Exported with ${parentName}.` : `Exported once ${parentName} is approved.`)
    : s.level === "episode" ? "Its approved subtasks are exported."
    : "Checked; only subtasks are exported.";

  return (
    <aside className="editor" aria-label="Selected segment">
      <div className="crumb">
        {chain.length === 0 ? <span>&nbsp;</span> : chain.map((a, i) => (
          <span key={a.id}>{i > 0 && " › "}{LEVEL_NAMES[a.level]} <span className="mono">{p.view.labels[a.id]}</span></span>
        ))}
      </div>
      <h2 className="ehead">
        {s.idle ? `Idle ${s.level}` : LEVEL_NAMES[s.level]} <span className="mono">{label}</span>
      </h2>
      <div className="statusline">
        <Glyph name={s.review.status} /><span className="word">{word}</span>
        {hint.map((h) => <Fragment key={h}><span className="sep">·</span><span className="meta">{h}</span></Fragment>)}
        {s.idle && <><span className="sep">·</span><span className="idle-tag">Idle</span></>}
        {edited && <><span className="sep">·</span><Glyph name="edited" /><span>Edited</span></>}
        {s.review.reviewer && <span className="meta">· {s.review.reviewer}</span>}
      </div>
      <div className="meta status-note">{meaning}</div>
      {s.validation_error && (
        <div className="msg err" role="note"><Glyph name="error" /><span>{s.validation_error}</span></div>
      )}
      {p.blocked && (
        <div className="msg err" role="alert"><Glyph name="error" /><span>{p.blocked}</span></div>
      )}
      <div className="meta">
        From <span className="mono">{s.provenance.model}</span>
        {s.provenance.version && <> · {s.provenance.version}</>}
        {s.provenance.confidence !== null && <> · confidence <span className="mono">{s.provenance.confidence.toFixed(2)}</span></>}
        {s.review.derived_from.length > 0 && <> · split from <span className="mono">{s.review.derived_from.join(", ")}</span></>}
      </div>
      {s.level === "subtask" && (
        // The label mistake line (design review DR10/DR11): ink-2, never amber, never a status glyph.
        <div className="meta mistake">
          Label mistake: {mistakeText(s, p.view.mistakes[s.id] ?? [])}
          <span className="sep">·</span>
          <button type="button" className="linkbtn" ref={mistakeRef} aria-haspopup="menu" onClick={p.onMistake}
            disabled={p.disabled}>Change</button> <kbd>T</kbd>
        </div>
      )}
      <div className="frames">
        <label>Start</label>
        <div className="field"><span className="f">f</span>{formatFrame(s.start_frame)}</div>
        <button className="btn" onClick={p.onSetStart} disabled={p.disabled || fixed} title={fixedWhy}><kbd>[</kbd> to playhead</button>
        <label>End</label>
        <div className="field"><span className="f">f</span>{formatFrame(s.end_frame)}</div>
        <button className="btn" onClick={p.onSetEnd} disabled={p.disabled || fixed} title={fixedWhy}><kbd>]</kbd> to playhead</button>
        <label>Length</label>
        <div className="meta"><span className="mono">{((s.end_frame - s.start_frame) / fps).toFixed(2)}</span> s</div>
        <span />
        {s.level === "subtask" && <>
          <label>Outcome</label>
          <div>{s.outcome === "failed" ? <span className="failed-tag">{OUTCOME_WORD.failed}</span>
            : <span className="meta">{s.outcome ? OUTCOME_WORD[s.outcome] : "Not rated"}</span>}</div>
          <button className="btn" aria-pressed={s.outcome === "failed"} aria-label="Failed attempt"
            title={s.outcome === "failed" ? "Mark it a success (F)" : "Mark it a failed attempt (F)"}
            onClick={p.onToggleFailed} disabled={p.disabled}>Failed <kbd>F</kbd></button>
        </>}
      </div>
      {original && (original.start_frame !== s.start_frame || original.end_frame !== s.end_frame) && (
        <div className="orig">Original frames: <s className="mono">{formatFrame(original.start_frame)}–{formatFrame(original.end_frame)}</s></div>
      )}
      {original && s.level === "subtask" && original.outcome !== s.outcome && (
        <div className="orig">Original outcome: <s>{original.outcome ? OUTCOME_WORD[original.outcome] : "Not rated"}</s></div>
      )}
      <div>
        <label className="sr-only" htmlFor="desc">{s.level === "episode" ? "Task name" : "Description"}</label>
        <textarea id="desc" ref={textRef} rows={3} value={draft} disabled={p.disabled || fixed} title={fixedWhy}
          {...(naming ? comboProps(names, "desc-names") : {})}
          placeholder={s.level === "episode" ? "Task name" : "Name this step (E)"}
          onChange={(e) => { setDraft(e.target.value); names.open(); }} onMouseDown={names.open}
          onBlur={() => { names.close(); if (!skipCommit.current) commitText(); }}
          onKeyDown={(e) => {
            if (names.onKeyDown(e)) return; // ↑/↓, Enter on a highlighted name, the first Esc (design D29, D31)
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); commitText(); e.currentTarget.blur(); }
            if (e.key === "Escape") { e.preventDefault(); setDraft(s.text); requestAnimationFrame(() => textRef.current?.blur()); }
          }} />
        {naming && <NameList list={names} listId="desc-names" field={textRef} onPick={pickName} />}
        {original && original.text !== s.text && <div className="orig">Original: <s>{original.text}</s></div>}
      </div>
      {s.level === "episode" && total > 0 && (
        <div className="closeout-note">
          Episode <span className="mono">{label}</span> · <span className="num">{done}</span><span className="dimnum">/{total}</span> subtasks decided · Approve episode? <kbd>A</kbd>
        </div>
      )}
      <div className="actions">
        <button className="btn primary" onClick={() => p.onStatus("approved")} disabled={p.disabled}>Approve <kbd>A</kbd></button>
        <button className="btn reject" onClick={() => p.onStatus("rejected")} disabled={p.disabled}>Reject <kbd>R</kbd></button>
      </div>
      {/* A fixed 3×2 grid, always rendered, so clicking a segment shows its add and delete options and the buttons
          never move under the cursor; an unavailable one is aria-disabled with its reason (design DS-2, H8, O2). */}
      <div className="actions grid">
        <Ghost label="Add above" name="Add a step above" off={!structural} why="Only live subtasks and other segments"
          onClick={() => p.onAdd("before")} disabled={p.disabled} />
        <Ghost label="Add below" name="Add a step below" off={!structural} why="Only live subtasks and other segments"
          onClick={() => p.onAdd("after")} disabled={p.disabled} />
        <Ghost label="Delete" keys="⌘⌫" name={s.level === "episode" ? "Delete the episode and its subtasks" : "Delete"}
          off={s.review.deleted || fixed} why={fixed ? "The dataset's episode can be rejected, not deleted" : "Already deleted"}
          onClick={p.onDelete} disabled={p.disabled} />
        <Ghost label="Merge next" keys="M" name="Merge with next" off={!next}
          why={structural ? `Last in ${parentName}` : "Only live subtasks and other segments"}
          onClick={p.onMerge} disabled={p.disabled} />
        <Ghost label="Pending" keys="U" name="Mark pending" off={pending} why="Already pending"
          onClick={() => p.onStatus("pending")} disabled={p.disabled} />
        <Ghost label="Span idle" keys="⇧I" name="Mark this span idle"
          off={!(s.review.status === "rejected" && PUSH_LEVELS.has(s.level))} why="Reject it first"
          onClick={p.onSpanIdle} disabled={p.disabled} />
      </div>
      <section className="comments" aria-label="Comments">
        {s.review.comments.map((c, i) => (
          <div className="comment" key={i}>
            <div className="who">{c.author} · <span className="mono">{c.at.slice(11, 16)}</span></div>
            <p>{c.text}</p>
          </div>
        ))}
        <label className="sr-only" htmlFor="comment">Add a comment</label>
        <input id="comment" ref={commentRef} className="comment-input" placeholder="Add a comment (C), Enter to post"
          value={comment} disabled={p.disabled} onChange={(e) => setComment(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && comment.trim()) { p.onComment(comment.trim()); setComment(""); }
            if (e.key === "Escape") e.currentTarget.blur();
          }} />
      </section>
      <div className="keys">
        <span><kbd>J</kbd><kbd>K</kbd> next / previous</span><span><kbd>N</kbd> next pending</span><span><kbd>?</kbd> all keys</span>
      </div>
    </aside>
  );
});


/** A ghost button that stays rendered when unavailable: aria-disabled, its reason in the title, and no action. */
function Ghost({ label, keys, name, off, why, onClick, disabled }: {
  label: string; keys?: string; name: string; off: boolean; why: string; onClick: () => void; disabled: boolean;
}) {
  return (
    <button type="button" className="btn ghost" aria-label={name} aria-disabled={off || undefined}
      title={off ? why : name} onClick={() => !off && onClick()} disabled={disabled}>
      {label}{keys && <kbd>{keys}</kbd>}
    </button>
  );
}
