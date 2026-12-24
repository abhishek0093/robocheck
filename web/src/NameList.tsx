// The step-name list (eng D24/D25, design review 2026-12-22 D28-D33): a WAI-ARIA 1.2 combobox with list autocomplete
// and manual selection. Focus stays in the name box; the list floats in a portal under it with RowMenu's look, but it
// never takes focus, so typing goes on while it is open.
import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { createPortal } from "react-dom";
import { hasNames, moveHighlight, nameChoices, type NameChoices } from "./names";

interface Options {
  here: string[]; // this episode's step names, once per use
  task: [string, number][]; // the task's other episodes' names with their uses (from the server)
  text: string; // what the box holds now
  saved: string; // the step's saved name ("" for a new step): the list is unfiltered until the text differs
  onPick: (name: string) => void;
}

export interface NameListState {
  choices: NameChoices;
  shown: boolean;
  active: number | null;
  query: string; // the text the rows are filtered by, for the bold match ("" while unfiltered)
  open: () => void;
  close: () => void;
  /** Keys in the box: true if the list used the key, and the box must not act on it too. */
  onKeyDown: (e: KeyboardEvent<HTMLElement>) => boolean;
}

export function useNameList({ here, task, text, saved, onPick }: Options): NameListState {
  const [isOpen, setOpen] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const choices = useMemo(() => nameChoices(here, task, text, saved), [here, task, text, saved]);
  const shown = isOpen && hasNames(here, task) && (choices.options.length > 0 || choices.notice !== null);
  // Typing filters again and clears the highlight (D29); with no saved change the list stays unfiltered.
  useEffect(() => setActive(null), [text]);
  useEffect(() => { if (!shown) setActive(null); }, [shown]);

  const onKeyDown = (e: KeyboardEvent<HTMLElement>): boolean => {
    const stop = () => { e.preventDefault(); e.stopPropagation(); return true; };
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!shown) {
        if (e.key !== "ArrowDown" || !hasNames(here, task)) return false;
        setOpen(true); // ↓ reopens a closed list (D27)
        return stop();
      }
      setActive(moveHighlight(active, choices.options.length, e.key));
      return stop();
    }
    if (e.key === "Enter" && !e.shiftKey && shown && active !== null) {
      const name = choices.options[active]?.name;
      setOpen(false);
      if (name !== undefined) onPick(name);
      return stop();
    }
    if (e.key === "Escape" && shown) {
      setOpen(false); // the first Esc closes the list and keeps the text; the next does what Esc did before (D31)
      return stop();
    }
    if (e.key === "Tab") setOpen(false); // and Tab goes on as before (D27)
    return false;
  };

  return { choices, shown, active, query: text !== saved ? text.trim() : "", open: () => setOpen(true),
    close: () => setOpen(false), onKeyDown };
}

/** The ARIA attributes of the name box while it owns a name list. */
export function comboProps(list: NameListState, listId: string) {
  return {
    role: "combobox", "aria-autocomplete": "list" as const, "aria-expanded": list.shown, "aria-controls": listId,
    "aria-activedescendant": list.shown && list.active !== null ? `${listId}-${list.active}` : undefined,
  };
}

/** The name with the first match of the query at weight 500 (design Pass 1). */
function Marked({ name, query }: { name: string; query: string }) {
  const at = query ? name.toLowerCase().indexOf(query.toLowerCase()) : -1;
  if (at < 0) return <>{name}</>;
  return <>{name.slice(0, at)}<b>{name.slice(at, at + query.length)}</b>{name.slice(at + query.length)}</>;
}

export function NameList({ list, listId, field, maxWidth, onPick }: {
  list: NameListState; listId: string; field: RefObject<HTMLElement | null>; maxWidth?: number;
  onPick: (name: string) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number; width: number } | null>(null);
  const [status, setStatus] = useState("");
  const { choices, shown, active, query } = list;

  // 2px under the field and as wide as it (capped in the panel); flips above near the window bottom (RowMenu's rule).
  useLayoutEffect(() => {
    if (!shown) return;
    const place = () => {
      const box = field.current?.getBoundingClientRect();
      const el = ref.current;
      if (!box || !el) return;
      const width = Math.min(box.width, maxWidth ?? box.width);
      const below = box.bottom + 2;
      const top = below + el.offsetHeight > window.innerHeight - 8 ? Math.max(8, box.top - el.offsetHeight - 2) : below;
      setPos({ left: box.left, top, width });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => { window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); };
  }, [shown, field, maxWidth, choices]);

  useEffect(() => {
    if (active !== null) document.getElementById(`${listId}-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [active, listId]);

  // "n names" for screen readers once typing pauses (design Pass 6).
  useEffect(() => {
    if (!shown) return setStatus("");
    const timer = window.setTimeout(() => {
      const n = choices.options.length;
      setStatus(`${n} name${n === 1 ? "" : "s"}`);
    }, 500);
    return () => clearTimeout(timer);
  }, [shown, choices]);

  let index = -1;
  return (
    <>
      <div className="sr-only" aria-live="polite">{status}</div>
      <div className="sr-only" aria-live="polite">{shown && choices.notice !== null ? `New name ${choices.notice}` : ""}</div>
      {shown && createPortal(
        <div className="row-menu name-list" ref={ref}
          style={{ left: pos?.left ?? 0, top: pos?.top ?? 0, width: pos?.width, visibility: pos ? undefined : "hidden" }}
          onMouseDown={(e) => e.preventDefault()}>
          {choices.options.length > 0 && (
            <div role="listbox" id={listId} aria-label="Step names" className="name-options">
              {choices.groups.map((g, gi) => (
                <div role="group" key={g.title} aria-labelledby={`${listId}-g${gi}`}>
                  <div className="name-group" id={`${listId}-g${gi}`}>{g.title}</div>
                  {g.options.map((o) => {
                    index += 1;
                    const i = index;
                    return (
                      <div role="option" key={o.name} id={`${listId}-${i}`} aria-selected={i === active}
                        aria-label={`${o.name}, used ${o.uses} time${o.uses === 1 ? "" : "s"}`} title={o.name}
                        className={`name-option${i === active ? " active" : ""}`}
                        onClick={() => onPick(o.name)}>
                        <span className="name-text"><Marked name={o.name} query={query} /></span>
                        <span className="name-uses">{o.uses}</span>
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          )}
          {choices.notice !== null && (
            <Fragment>
              {choices.options.length > 0 && <div className="menu-rule" role="separator" />}
              <div className="name-notice">New name "<span>{choices.notice}</span>" · <kbd>⏎</kbd></div>
            </Fragment>
          )}
        </div>,
        document.body,
      )}
    </>
  );
}
