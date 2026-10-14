// The outline row menu (plan 2026-10-11 H7): add above / below, merge, delete or restore. It floats in a portal
// outside the tree, so Enter, Escape and the arrows act on the menu only (WAI-ARIA menu pattern: Escape closes it
// and focus returns to the row that opened it).
import { Fragment, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";

export interface MenuItem {
  label: string;
  key?: string;
  danger?: boolean; // Delete, in `rejected` text like the Reject button
  divider?: boolean; // a rule above this item
  disabled?: boolean; // shown with aria-disabled and its reason in `title`, never hidden
  title?: string;
  onSelect: () => void;
}

/** align "end": right-aligned under the anchor (a row's "⋯"); "start": from the anchor's left (a point on the timeline). */
export function RowMenu({ anchor, label, items, onClose, align = "end" }: {
  anchor: DOMRect; label: string; items: MenuItem[]; onClose: () => void; align?: "start" | "end";
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: anchor.right, top: anchor.bottom + 2 });
  const [active, setActive] = useState(() => Math.max(0, items.findIndex((i) => !i.disabled)));

  // Under the anchor; flips above it near the bottom of the window.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const { offsetWidth: w, offsetHeight: h } = el;
    const left = Math.max(8, Math.min(align === "start" ? anchor.left : anchor.right - w, window.innerWidth - w - 8));
    const below = anchor.bottom + 2;
    setPos({ left, top: below + h > window.innerHeight - 8 ? Math.max(8, anchor.top - h - 2) : below });
  }, [anchor, align]);

  useEffect(() => {
    ref.current?.querySelectorAll<HTMLElement>("[role='menuitem']")[active]?.focus();
  }, [active]);

  useEffect(() => {
    const away = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) onClose(); };
    window.addEventListener("mousedown", away, true);
    return () => window.removeEventListener("mousedown", away, true);
  }, [onClose]);

  function activate(i: number) {
    const item = items[i];
    if (!item || item.disabled) return;
    onClose();
    item.onSelect();
  }

  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    const last = items.length - 1;
    const moves: Record<string, () => void> = {
      ArrowDown: () => setActive((i) => (i >= last ? 0 : i + 1)),
      ArrowUp: () => setActive((i) => (i <= 0 ? last : i - 1)),
      Home: () => setActive(0),
      End: () => setActive(last),
      Enter: () => activate(active),
      " ": () => activate(active),
      Escape: onClose,
      Tab: onClose,
    };
    const move = moves[e.key];
    if (!move) return;
    e.preventDefault();
    e.stopPropagation();
    move();
  }

  return createPortal(
    <div className="row-menu" role="menu" aria-label={label} ref={ref} style={{ left: pos.left, top: pos.top }}
      onKeyDown={onKey}>
      {items.map((item, i) => (
        <Fragment key={item.label}>
          {item.divider && <div className="menu-rule" role="separator" />}
          <button type="button" role="menuitem" className={`menu-item${item.danger ? " danger" : ""}`}
            aria-disabled={item.disabled || undefined} title={item.title} tabIndex={i === active ? 0 : -1}
            onClick={() => activate(i)} onMouseEnter={() => setActive(i)}>
            <span>{item.label}</span>{item.key && <kbd>{item.key}</kbd>}
          </button>
        </Fragment>
      ))}
    </div>,
    document.body,
  );
}
