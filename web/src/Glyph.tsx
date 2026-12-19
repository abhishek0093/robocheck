// Status glyphs as an SVG sprite: IBM Plex has no ○ ✓ ✕ ⚠ ✎ ✦ (DESIGN.md, Typography).
import type { Status } from "./types";

export type GlyphName = Status | "error" | "edited" | "model";

export const STATUS_WORD: Record<GlyphName, string> = {
  pending: "Pending", approved: "Approved", rejected: "Rejected", error: "Error", edited: "Edited", model: "Model draft",
};

export function GlyphSprite() {
  return (
    <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden="true">
      <symbol id="g-pending" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.25" /></symbol>
      <symbol id="g-approved" viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" /></symbol>
      <symbol id="g-rejected" viewBox="0 0 16 16"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7" /></symbol>
      <symbol id="g-error" viewBox="0 0 16 16"><path d="M8 2.5l6 10.5H2z" /><path d="M8 6.75v3" /><path d="M8 11.6v.1" /></symbol>
      <symbol id="g-edited" viewBox="0 0 16 16"><path d="M3 13l.75-3L10.5 3.25l2.25 2.25L6 12.25z" /><path d="M9.25 4.5l2.25 2.25" /></symbol>
      <symbol id="g-model" viewBox="0 0 16 16"><path d="M8 2.5c.5 3 2.5 5 5.5 5.5c-3 .5-5 2.5-5.5 5.5c-.5-3-2.5-5-5.5-5.5c3-.5 5-2.5 5.5-5.5z" /></symbol>
    </svg>
  );
}

export function Glyph({ name, title }: { name: GlyphName; title?: string }) {
  return (
    <svg className={`gl ${name}`} role={title ? "img" : undefined} aria-label={title} aria-hidden={title ? undefined : true}>
      {title && <title>{title}</title>}
      <use href={`#g-${name}`} />
    </svg>
  );
}

/** The glyph a segment shows: a flagged segment shows the error glyph whatever its status. */
export function glyphFor(status: Status, flagged: boolean): GlyphName {
  return flagged ? "error" : status;
}
