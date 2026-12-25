import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { hasRowMenu, hiddenDeleted, segmentName } from "./blocks";
import { Glyph, glyphFor, STATUS_WORD } from "./Glyph";
import { leftOutRows, placeLeftOut, type LeftOut } from "./leftout";
import { scrollRowIntoView } from "./motion";
import { ancestors } from "./nav";
import type { ReviewFile, Segment, Skipped, View, WalkLevel } from "./types";

interface Props {
  doc: ReviewFile;
  view: View;
  selected: string | null;
  chip: WalkLevel;
  onChip: (level: WalkLevel) => void;
  onSelect: (id: string) => void;
  onAdd: () => void;
  onIdle: () => void;
  onReload: () => void;
  menuFor: string | null; // the row whose menu is open
  onMenu: (id: string, anchor: DOMRect) => void;
  skipped: Skipped[]; // labels the import left out (design DR5)
  onSeek: (frame: number) => void;
  locked: boolean; // a dataset's episode never has cycles
  source: ReactNode; // which draft the labels started from
}

interface Row {
  key: string;
  seg: Segment;
  depth: number;
  closeOut?: boolean;
  hasKids: boolean;
  open: boolean;
}

const CHIPS: [WalkLevel, string][] = [["cycle", "Cycles"], ["episode", "Episodes"], ["subtask", "Subtasks"]];
const DEPTH_OPEN: Record<WalkLevel, number> = { cycle: 0, episode: 1, subtask: 2 };
const byTime = (a: Segment, b: Segment) => a.start_frame - b.start_frame || a.end_frame - b.end_frame;
const HIDE_DELETED = "robocheck.hideDeleted"; // a per-browser choice; the deleted segments stay in the file
const HIDE_LEFT_OUT = "robocheck.hideLeftOut"; // likewise for the labels the import left out (design DR5)

export function Outline({ doc, view, selected, chip, onChip, onSelect, onAdd, onIdle, onReload, menuFor, onMenu, skipped,
  onSeek, locked, source }: Props) {
  const [toggled, setToggled] = useState<Record<string, boolean>>({});
  const treeRef = useRef<HTMLDivElement>(null);
  const covered = useMemo(() => new Set(view.covered), [view.covered]);
  // "Hide deleted" leaves deleted rows out of the outline to free up space (investigation 2026-10-11).
  const [hideDeleted, setHideDeleted] = useState(() => {
    try { return localStorage.getItem(HIDE_DELETED) === "1"; } catch { return false; }
  });
  const hideable = useMemo(() => hiddenDeleted(doc), [doc]);
  const toggleDeleted = () => setHideDeleted((h) => {
    try { localStorage.setItem(HIDE_DELETED, h ? "0" : "1"); } catch { /* storage blocked: the choice lasts this page */ }
    return !h;
  });

  // Left-out labels are shown by default; the reviewer can hide them, per browser (design DR5).
  const [hideLeftOut, setHideLeftOut] = useState(() => {
    try { return localStorage.getItem(HIDE_LEFT_OUT) === "1"; } catch { return false; }
  });
  const toggleLeftOut = () => setHideLeftOut((h) => {
    try { localStorage.setItem(HIDE_LEFT_OUT, h ? "0" : "1"); } catch { /* storage blocked: the choice lasts this page */ }
    return !h;
  });
  const leftOut = useMemo(() => leftOutRows(skipped, doc.video.fps, doc.video.num_frames),
    [skipped, doc.video.fps, doc.video.num_frames]);

  useEffect(() => setToggled({}), [chip]);

  const kids = useMemo(() => {
    const m = new Map<string | null, Segment[]>();
    for (const s of doc.segments) {
      if (hideDeleted && hideable.has(s.id)) continue;
      // A parentless episode or subtask sits at the top level, in time order with cycles and others.
      const key = s.level === "cycle" || s.level === "other" ? null : s.parent_id;
      m.set(key, [...(m.get(key) ?? []), s]);
    }
    for (const list of m.values()) list.sort(byTime);
    return m;
  }, [doc, hideDeleted, hideable]);

  const forcedOpen = useMemo(() => new Set(ancestors(doc, selected).map((a) => a.id)), [doc, selected]);

  const rows = useMemo(() => {
    const out: Row[] = [];
    const visit = (s: Segment, depth: number) => {
      const children = kids.get(s.id) ?? [];
      const open = children.length > 0 && (forcedOpen.has(s.id) || (toggled[s.id] ?? depth < DEPTH_OPEN[chip]));
      out.push({ key: s.id, seg: s, depth, hasKids: children.length > 0, open });
      if (!open) return;
      children.forEach((c) => visit(c, depth + 1));
      if (s.level === "episode" && chip === "subtask" && children.length > 0)
        out.push({ key: `${s.id}-closeout`, seg: s, depth: depth + 1, closeOut: true, hasKids: false, open: false });
    };
    (kids.get(null) ?? []).forEach((s) => visit(s, 0));
    return out;
  }, [kids, toggled, chip, forcedOpen]);

  // What the tree shows: the segment rows, with the left-out labels at their time positions unless hidden.
  const shown = useMemo(() => placeLeftOut(rows.map((r) => ({ ...r, start: r.seg.start_frame })),
    hideLeftOut ? [] : leftOut), [rows, leftOut, hideLeftOut]);

  // In the subtask walk an episode is reached on its close-out row (design D6), so that row is the selected one.
  const isSelected = (r: Row) =>
    r.seg.id === selected && (r.closeOut || !rows.some((x) => x.closeOut && x.seg.id === selected));

  useEffect(() => {
    const tree = treeRef.current;
    const row = tree?.querySelector<HTMLElement>("[aria-selected='true']");
    if (!tree || !row) return;
    scrollRowIntoView(tree, row);
    // Roving focus: when the reviewer is moving through the tree with the keyboard, focus follows the selection.
    if (tree.contains(document.activeElement) && document.activeElement !== row) row.focus({ preventScroll: true });
  }, [selected, rows]);

  function onTreeKey(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const i = rows.findIndex(isSelected);
    const next = rows[Math.min(rows.length - 1, Math.max(0, i + (e.key === "ArrowDown" ? 1 : -1)))];
    if (next) onSelect(next.seg.id);
  }

  // Subtask and other rows get the full menu; an episode with no subtasks gets "Add subtask"; nothing else does.
  const menuKind = (r: Row): boolean => !r.closeOut && hasRowMenu(doc, r.seg);

  const counts = useMemo(() => {
    const c: Record<WalkLevel, number> = { cycle: 0, episode: 0, subtask: 0 };
    for (const s of doc.segments) if (s.level !== "other") c[s.level] += 1;
    return c;
  }, [doc]);

  return (
    <nav className="outline" aria-label="Outline">
      {source}
      <div className="chips" role="group" aria-label="Level">
        {CHIPS.map(([level, name], i) => !(locked && level === "cycle") && (
          <button key={level} className={`chip${chip === level ? " on" : ""}`} aria-pressed={chip === level}
            disabled={counts[level] === 0} onClick={() => onChip(level)} title={`${name} (${i + 1})`}>
            {name}{counts[level] === 0 && " (0)"}
          </button>
        ))}
      </div>
      {(hideable.size > 0 || leftOut.length > 0) && (
        <div className="outline-tools">
          {leftOut.length > 0 && (
            <button type="button" className="linkbtn" onClick={toggleLeftOut}
              title={hideLeftOut ? undefined : "Hide the labels the import could not show; they stay listed in imports/"}>
              {hideLeftOut ? `Show left out (${leftOut.length})` : `Hide left out (${leftOut.length})`}
            </button>
          )}
          {hideable.size > 0 && (
            <button type="button" className="linkbtn" onClick={toggleDeleted}
              title={hideDeleted ? undefined : "Leave deleted steps out of this list; they stay in the file and ⌘Z still works"}>
              {hideDeleted ? `Show deleted (${hideable.size})` : `Hide deleted (${hideable.size})`}
            </button>
          )}
        </div>
      )}
      {doc.segments.length === 0 ? (
        <div className="empty">
          <p>No predictions yet</p>
          <div className="actions">
            <button className="btn" onClick={onReload}>Reload</button>
            <button className="btn" onClick={onAdd}>Add segment at playhead <kbd>+</kbd></button>
            <button className="btn" onClick={onIdle}>Mark idle at playhead <kbd>I</kbd></button>
          </div>
        </div>
      ) : (
        <div className="tree" role="tree" aria-label="Segments in time order" ref={treeRef} onKeyDown={onTreeKey}>
          {shown.map((r) => "text" in r ? <LeftOutRow key={r.key} item={r} onSeek={onSeek} /> : (
            <OutlineRow key={r.key} row={r} view={view} selected={isSelected(r)} covered={covered.has(r.seg.id)} onSelect={onSelect}
              menu={menuKind(r)} menuOpen={menuFor === r.seg.id && !r.closeOut} onMenu={onMenu}
              onToggle={(id, open) => {
                setToggled((t) => ({ ...t, [id]: open }));
                // forcedOpen keeps the selection's ancestors open, so collapsing one selects it instead.
                if (!open && forcedOpen.has(id)) onSelect(id);
              }} />
          ))}
        </div>
      )}
    </nav>
  );
}

/** A label the import left out (design DR5): not a segment, so no status, number or menu, and J/K, N and ↑/↓ pass
 *  it by; a click moves the playhead there, so the reviewer can add the real step with +. */
function LeftOutRow({ item, onSeek }: { item: LeftOut & { depth: number }; onSeek: (frame: number) => void }) {
  return (
    <div role="treeitem" aria-level={item.depth + 1} aria-selected={false} tabIndex={-1} className="row left-out"
      style={{ ["--d" as string]: item.depth }} aria-label={`${item.text}, Left out by import`}
      onClick={() => onSeek(item.frame)}>
      <span className="tw" />
      <span className="left-out-tag">left out</span>
      <span className="rtext">{item.text}</span>
    </div>
  );
}

function OutlineRow({ row, view, selected, covered, onSelect, onToggle, menu, menuOpen, onMenu }: {
  row: Row; view: View; selected: boolean; covered: boolean;
  onSelect: (id: string) => void; onToggle: (id: string, open: boolean) => void;
  menu: boolean; menuOpen: boolean; onMenu: (id: string, anchor: DOMRect) => void;
}) {
  const s = row.seg;
  const label = view.labels[s.id];
  const fullName = segmentName(view, s);
  const flagged = s.validation_error !== null;
  const glyph = glyphFor(s.review.status, flagged);
  const common = {
    role: "treeitem", "aria-level": row.depth + 1, "aria-selected": selected, tabIndex: selected ? 0 : -1,
    onClick: () => onSelect(s.id),
    style: { ["--d" as string]: row.depth },
  } as const;

  if (row.closeOut) {
    const [done, total] = view.children[s.id] ?? [0, 0];
    return (
      <div {...common} className={`row closeout${selected ? " selected" : ""}`}
        aria-label={`${fullName}, ${done} of ${total} subtasks decided, approve episode with A`}>
        <span className="rname">{label}</span><span>·</span>
        <span><span className="num">{done}</span><span className="dimnum">/{total} decided</span></span>
        <kbd className="closeout-key" title="Approve episode">A</kbd>
      </div>
    );
  }
  const word = s.review.deleted ? "Deleted" : STATUS_WORD[s.review.status];
  const statusWord = flagged ? `${word}, error: ${s.validation_error}` : word;
  const plainIdle = s.idle && s.text === "Idle";
  // "Idle subtask 2.3.5, Approved", adding the text only when it says more than "Idle" (design DS-9).
  const name = s.idle ? `Idle ${s.level}${label ? ` ${label}` : ""}, ${statusWord}${plainIdle ? "" : `, ${s.text}`}`
    : `${fullName}, ${s.text}, ${statusWord}`;
  return (
    <div {...common} aria-expanded={row.hasKids ? row.open : undefined} data-id={s.id}
      className={`row ${s.review.status}${covered ? " covered" : ""}${flagged ? " flagged" : ""}${selected ? " selected" : ""}`}
      aria-label={`${name}${s.outcome === "failed" ? ", failed attempt" : ""}${view.edited[s.id] ? ", edited" : ""}`}
      onContextMenu={menu ? (e) => { e.preventDefault(); onMenu(s.id, e.currentTarget.getBoundingClientRect()); } : undefined}>
      {row.hasKids ? (
        <button className="tw" tabIndex={-1} aria-label={row.open ? "Collapse" : "Expand"}
          onClick={(e) => { e.stopPropagation(); onToggle(s.id, !row.open); }}>
          {row.open ? "▾" : "▸"}
        </button>
      ) : <span className="tw" />}
      <Glyph name={glyph} title={flagged ? "Error" : STATUS_WORD[s.review.status]} />
      <span className="rname">{s.level === "cycle" || s.level === "other" ? fullName : label}</span>
      {s.idle && <span className="idle-tag">Idle</span>}
      {s.outcome === "failed" && <span className="failed-tag">Failed</span>}
      {!plainIdle && <span className="rtext">{s.text || <em className="meta">No description</em>}</span>}
      {/* A fixed slot, so the text never reflows: ✎ when edited, "⋯" on hover, selection or focus (design H7a). */}
      <span className="rslot">
        {view.edited[s.id] && <Glyph name="edited" title="Edited" />}
        {menu && (
          <button type="button" className="rmenu" tabIndex={-1} aria-haspopup="menu" aria-expanded={menuOpen}
            aria-label={`Actions for ${fullName}`} title="Actions (Shift+F10)"
            onClick={(e) => { e.stopPropagation(); onMenu(s.id, e.currentTarget.closest(".row")!.getBoundingClientRect()); }}>
            ⋯
          </button>
        )}
      </span>
    </div>
  );
}
