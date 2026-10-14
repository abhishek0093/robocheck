import { useEffect, useRef, type ReactNode } from "react";
import { KEY_LIST } from "./keys";

function Dialog({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>("button")?.focus();
  }, []);
  return (
    <div className="scrim" onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="dialog-title" ref={ref}>
        <h3 id="dialog-title">{title}</h3>
        {children}
      </div>
    </div>
  );
}

/** Switching videos with unsaved changes (design D4). */
export function LeavePrompt({ unsaved, onSave, onDiscard, onCancel }: {
  unsaved: number; onSave: () => void; onDiscard: () => void; onCancel: () => void;
}) {
  return (
    <Dialog title="Save your changes first?" onClose={onCancel}>
      <p className="meta">This video has <span className="mono">{unsaved}</span> unsaved {unsaved === 1 ? "change" : "changes"}.</p>
      <div className="actions">
        <button className="btn primary" onClick={onSave}>Save</button>
        <button className="btn" onClick={onDiscard}>Discard</button>
        <button className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </Dialog>
  );
}

/** Someone saved this video since the page opened it (eng D3). */
export function ConflictDialog({ conflict, unsaved, onOverwrite, onReload, onCancel }: {
  conflict: { revision: number; saved_by: string | null; saved_at: string | null };
  unsaved: number; onOverwrite: () => void; onReload: () => void; onCancel: () => void;
}) {
  const when = conflict.saved_at ? new Date(conflict.saved_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : null;
  return (
    <Dialog title="Changed elsewhere since you opened it" onClose={onCancel}>
      <p className="meta">
        Revision <span className="mono">{conflict.revision}</span> was saved
        {conflict.saved_by && <> by {conflict.saved_by}</>}{when && <> at <span className="mono">{when}</span></>}.
        Overwrite replaces it with your version. Reload discards your <span className="mono">{unsaved}</span> unsaved
        {unsaved === 1 ? " change" : " changes"} and opens theirs.
      </p>
      <div className="actions">
        <button className="btn primary" onClick={onOverwrite}>Overwrite</button>
        <button className="btn" onClick={onReload}>Reload</button>
        <button className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </Dialog>
  );
}

/** What each status means, as decision rules (plan 2026-10-11 G). */
const STATUS_RULES: [string, string][] = [
  ["Pending", "Not decided yet."],
  ["Approved", "Span and text are right. Approved subtasks under an approved episode are exported."],
  ["Wrong span or text", "Fix it with [ ] or E, then A."],
  ["Wrong as given", "R rejects it; it stays in the walk so you can fix it later."],
  ["Not a real step", "Delete (⌘⌫). It leaves the walk; A restores it."],
  ["Two steps in one", "S cuts it at the playhead. One step in two: M merges with the next."],
  ["A step is missing", "Add above / below or + (mark it in the panel), or right-click a gap."],
  ["Nothing useful happens", "I at the playhead, or Shift+I on a rejected span. Idle is a label, not a status."],
];

export function KeyListDialog({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Keys" onClose={onClose}>
      <div className="keylist-scroll">
        <table className="keylist">
          <tbody>
            {KEY_LIST.map(([k, what]) => (
              <tr key={k}><td><kbd>{k}</kbd></td><td>{what}</td></tr>
            ))}
          </tbody>
        </table>
        <h4 className="keylist-head">Statuses</h4>
        <table className="keylist">
          <tbody>
            {STATUS_RULES.map(([when, what]) => (
              <tr key={when}><td>{when}</td><td>{what}</td></tr>
            ))}
          </tbody>
        </table>
        <p className="meta">The reviewer guide (docs/reviewer-guide.md) walks through every task.</p>
      </div>
      <p className="meta">Letter keys are off while you type in a text field. Enter saves the text, Esc cancels.</p>
      <div className="actions"><button className="btn" onClick={onClose}>Close</button></div>
    </Dialog>
  );
}
