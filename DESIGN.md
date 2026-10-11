---
# gstack: design-md-format=spec
name: egoreview
description: Calm machine-body chrome around a true-neutral video stage; contrast goes to the footage and to the work that's left.
colors:
  chrome-ground: "#E8EDE9"
  chrome-field: "#F6F8F6"
  chrome-hover: "#DCE3DE"
  chrome-rule: "#C6CFC9"
  chrome-edge: "#7A877F"
  row-selected: "#D6E2F8"
  ink-1: "#17201B"
  ink-2: "#44504A"
  ink-3: "#56635B"
  stage-well: "#111213"
  stage-ground: "#1B1C1D"
  stage-lane: "#26282A"
  stage-segment: "#33363A"
  stage-rule: "#4A4D52"
  stage-ink-1: "#ECEDEE"
  stage-ink-2: "#A7ABB0"
  accent: "#1B54C0"
  accent-hover: "#16479F"
  on-accent: "#FFFFFF"
  accent-on-dark: "#78A6FF"
  pending: "#4A5560"
  approved: "#16693A"
  rejected: "#AE2318"
  error: "#855300"
  approved-tint: "#DDEBE1"
  rejected-tint: "#F6E0DD"
  error-tint: "#F6E8CF"
  pending-dark: "#B4B9BE"
  approved-dark: "#62C985"
  rejected-dark: "#FF8F85"
  error-dark: "#EDB24A"
  lane-pending: "#A7ABB0"
  lane-approved: "#5A7E64"
  lane-rejected: "#B85C52"
  lane-error: "#EDB24A"
typography:
  heading:
    fontFamily: IBM Plex Sans
    fontWeight: 600
    fontSize: 20px
    lineHeight: 28px
  title:
    fontFamily: IBM Plex Sans
    fontWeight: 600
    fontSize: 16px
    lineHeight: 24px
  editor:
    fontFamily: IBM Plex Sans
    fontWeight: 400
    fontSize: 16px
    lineHeight: 24px
  body:
    fontFamily: IBM Plex Sans
    fontWeight: 400
    fontSize: 14px
    lineHeight: 20px
  label:
    fontFamily: IBM Plex Sans
    fontWeight: 500
    fontSize: 14px
    lineHeight: 20px
  counter:
    fontFamily: IBM Plex Mono
    fontWeight: 500
    fontSize: 20px
    lineHeight: 24px
    fontFeature: tnum
  mono:
    fontFamily: IBM Plex Mono
    fontWeight: 400
    fontSize: 14px
    lineHeight: 20px
    fontFeature: tnum
  key:
    fontFamily: IBM Plex Mono
    fontWeight: 400
    fontSize: 13px
    lineHeight: 18px
rounded:
  none: 0px
  chip: 2px
  control: 4px
  floating: 6px
spacing:
  2xs: 2px
  xs: 4px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 24px
  2xl: 32px
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.control}"
  button-primary-hover:
    backgroundColor: "{colors.accent-hover}"
  button-secondary:
    backgroundColor: "{colors.chrome-field}"
    textColor: "{colors.ink-1}"
    borderColor: "{colors.chrome-edge}"
    rounded: "{rounded.control}"
  button-secondary-hover:
    backgroundColor: "{colors.chrome-hover}"
  input:
    backgroundColor: "{colors.chrome-field}"
    borderColor: "{colors.chrome-edge}"
    rounded: "{rounded.control}"
  outline-row-selected:
    backgroundColor: "{colors.row-selected}"
    textColor: "{colors.ink-1}"
  toast:
    backgroundColor: "{colors.chrome-field}"
    textColor: "{colors.ink-1}"
    rounded: "{rounded.floating}"
  lane-track:
    backgroundColor: "{colors.stage-lane}"
    rounded: "{rounded.none}"
---

# egoreview

## Overview

**Creative North Star:** Color conditioning. Mid-century factories painted machine bodies a calm gray-green so the eye could rest, and put contrast on the point of operation. Here the chrome is the machine body, the video stage is the point of operation, and the loudest things on screen are the footage and the work that's left.

**Memorable thing:** calm certainty. "I always know where I am, what's left, and that nothing I do gets lost." Every rule below serves it.

**Product context:** an open-source review tool for egocentric factory video (Egocentric-10K). A reviewer checks model-predicted cycles, episodes and subtasks on 20-minute clips (about 130 segments), fixes boundaries and descriptions, and approves them for robot training. Users are annotators and robotics ML engineers in long keyboard-driven sessions on desktop monitors in daylight.

**Mode per surface:**
- **Operate:** the review screen and the sign-in screen. There is no marketing surface.

**Key characteristics:**
- Settled, not exciting: nothing shouts except pending work.
- The blue selection, the blue playhead and the selected segment line up.
- Hollow outlines show what's left, like a 5S shadow board.

Sources: the review-screen design review (D3-D15), its eng review (D1-D14), and this consultation (2026-10-09), with one independent Claude-subagent proposal. Preview: `~/.gstack/projects/egoreview/designs/design-system-20261009/preview.html`.

## Colors

**Strategy:** Restrained. Neutrals carry everything; one cobalt accent; four status colors that appear only beside their glyph and word.

**Light or dark:** fixed by the use scene, not a toggle. Light chrome suits daylight offices. The dark stage surrounds the video so footage reads true. There is no dark mode.

**Two neutral families:**
- **Chrome (tools you operate):** a faint gray-green ramp, from `chrome-field` (inputs: the lightest surface is where you type) through `chrome-ground` (panels) to `chrome-edge` (input and button borders, at least 3:1).
- **Stage (evidence you judge):** mathematically neutral grays, so skin, metal and vests aren't color-shifted.
- Never use a stage gray in the chrome or a chrome tint on the stage.

**Accent:** `accent` marks selection, the playhead and the one primary action per view (Approve; Sign in; Overwrite in the conflict dialog). On the stage use `accent-on-dark`. The selected outline row uses the `row-selected` tint, never a colored edge.

**Status:**
- **Pending:** slate. **Approved:** green. **Rejected:** red. **Error:** amber.
- Each status uses its light value on chrome and its dark value on the stage.
- Status color is never used alone and never for decoration.
- "Edited" is a ✎ marker in `ink-2`, never a status color.

**Done goes quiet:**
- Pending rows and hollow lane outlines are the loudest status signals.
- Approved rows recede: text in `ink-2`, lane blocks a quiet `lane-approved` fill.
- Rejected rows are `ink-2` with the red ✕, struck through once a live segment replaced them; rejected lane blocks are hatched.
- The header counts carry the reward.

**Contrast (computed, WCAG 2.x):**
- Every text color is at least 4.8:1 on its background:
  - `ink-1` 14.1, `ink-2` 7.1 and `ink-3` 5.3 on `chrome-ground`.
  - `accent` 5.8 on chrome; white on `accent` 6.8.
  - Status colors on chrome: `pending` 6.4, `approved` 5.7, `rejected` 5.8, `error` 5.5.
  - On the stage: `stage-ink-1` 14.6, `stage-ink-2` 7.4, `accent-on-dark` 7.1.
- Lane shapes clear 3:1 against `stage-lane`: pending 6.4, approved 3.2, rejected 3.3, error 7.8.
- Text never sits on the `lane-approved` fill (3.9:1). Zoom-strip labels sit on a `stage-segment` backing.

## Typography

- **Faces.** IBM Plex Sans (400, 500, 600) for words and IBM Plex Mono (400, 500) for every number: frame numbers, timecodes, counts, segment labels like `2.3.4`.
- **Bundling.** Bundled from `@fontsource/ibm-plex-sans` and `@fontsource/ibm-plex-mono` 5.3.0 (OFL-1.1, verified 2026-10-09), Latin subset only, with no network font requests.
- **Overused-list exception.** Plex Sans is on the overused-as-display list. It is used here as UI text on an Operate surface, which that list allows. There is no display voice: the largest text is 20px.
- **Numbers outrank labels.** A value is Mono 500 in `ink-1` and its label is Sans 400 in `ink-2` (for example "Subtasks **47**/122").
- **Dimmed leading zeros.** Leading zeros in timecodes are dimmed to `ink-3` (or `stage-ink-2`), never removed: `00:0`4:56.03.
- **Tabular figures.** Plex Sans figures are tabular by default (all digits 600 units, measured). `font-variant-numeric: tabular-nums` is still set globally for fallback fonts.
- **Sizes:**
  - 13px: key hints and lane names only.
  - 14/20: lists and controls.
  - 16/24: the editor description and inputs.
  - 16/24 600: the video title and dialog titles.
  - 20/28 600: the segment heading.
  - 20/24 Mono 500: the frame counter.
  - Nothing larger.
- **Case.** Sentence case everywhere. No uppercase labels, no letter-spacing.
- **Status glyphs** (○ ✓ ✕ ⚠ ✎) ship as an inline SVG sprite drawn at a 1.5px stroke on a 16px box. IBM Plex has none of these glyphs (verified in the bundled files), and system fallbacks can render ⚠ as a color emoji.

## Layout

- **Desktop only.** The minimum is 1280×800; below that, a full-screen "Widen this window to at least 1280 px to review" notice (design review D11).
- **Three columns** (D3, D11):
  - **1440px and wider:** outline 280, editor 340, and the stage takes the rest.
  - **1280-1439px:** outline 240, editor 300.
  - **Header:** 48px across all three columns.
- **Outline:**
  - Rows are 28px, indented 16px per level. Cycle and other rows show their level word; episode and subtask rows show only their number (`2.3`, `2.3.4`), and the indentation says the level.
  - Every row carries its full name for screen readers.
  - The episode close-out row reads `2.3 · 6/6 decided` with an `A` key hint. The full "Approve episode?" prompt shows in the editor when that row is selected.
- **Stage, top to bottom:**
  - video
  - a 32px frame bar (play/pause button, counter, frame number, key hints); a click on the video also plays or pauses, and a click on the zoom-strip ruler or a lane gap moves the playhead
  - three 24px lanes with 4px gaps
  - a one-line lane legend
  - a 64px zoom strip, with a 20px timecode ruler and the selected episode ±5 s
- **Header:** wordmark, video picker, progress counts, then the error count ("⚠ Errors n", amber, jumps to the next flagged segment), then unsaved count and Save on the right.
- **Spacing:** a 4px base. Use 16px panel padding, 24px between editor sections and 8px between related controls.

## Elevation & Depth

- Panels are flat tone planes separated by 1px `chrome-rule` edges (`stage-rule` on the stage).
- Only floating things have a shadow: toasts, menus and dialogs, `0 4px 12px rgba(23, 32, 27, .16)`.
- No glows, gradients or nested cards.
- Dimmed zoom-strip padding is a 55% `stage-well` overlay.

## Shapes

- **Radius 0** for everything on the time axis (lanes, segment blocks, playhead, zoom strip, video frame) and for panels. A rounded corner blurs exactly where a boundary is.
- **Other radii:**
  - 2px: chips and key hints.
  - 4px: buttons and inputs.
  - 6px: toasts, menus and dialogs.
- No pills; nothing above 6px.
- **Lane shapes carry status where text can't fit.** Subtask blocks average about 5px wide.
  - **Pending:** a hollow 1.5px `lane-pending` outline.
  - **Approved:** a solid `lane-approved` fill.
  - **Rejected:** a 45° `lane-rejected` hatch. In the zoom strip a rejected segment that a live one replaced is a thin hatched bar underneath; one that nothing replaced, or the selected one, draws full height so it can be cropped and restored. While a rejected block is selected, each span where it still overlaps a live block of its level gets a hollow 1.5px `lane-error` outline (the crop guide), which goes once a crop clears it.
  - **Idle** (a label, not a status): a centred dot grid over the status shape, dots 0.9px solid fading to 1.2px on a 4px pitch; `stage-well` dots on approved blocks, `stage-ink-2` dots on pending, rejected and error blocks. No status colour, hatch or height change, so it combines with every status, with selection and with "other". Zoom-strip label "✓ 2.3.5 Idle" with the word in `stage-ink-2`; legend swatch the dots alone on `stage-lane`. Outline: a chip with a 1px dotted `ink-3` border, 2px radius, 14px `ink-2` text, and the description hidden when it is just "Idle". Editor: heading "Idle subtask 2.3.5", the chip in the status line, and "A pause, not a step: export skips it." in `ink-2`. Names: "Idle" or "Idle: <text>" on blocks, "Idle subtask 2.3.5, Approved" on outline rows.
  - **Error:** a hollow `lane-error` outline.
  - **Selected:** a 2px `accent-on-dark` outline outside the block.
  - **"Other" segments** in the cycle lane are drawn at half height.
- **Status is never color alone.** The editor shows glyph plus word. Outline rows and zoom-strip labels show the glyph, a distinct shape per status, with the word in the row's accessible name and as a hover tooltip; the 240px outline has no room for the word (approved preview, 2026-10-09).

## Components

- **Buttons:**
  - **Primary (`accent`):** one per view. Hover is `accent-hover`, and the focus ring is a 2px `accent` outline at a 2px offset.
  - **Secondary:** `chrome-field` with a `chrome-edge` border, and `chrome-hover` on hover.
  - **Reject:** secondary with `rejected` text.
  - **Ghost:** no border or fill, `ink-2` text, for actions that sit under the main ones. The editor shows them as a fixed 3×2 grid under Approve and Reject: Add above, Add below, Delete ⌘⌫, Merge next M, Pending U, Span idle ⇧I. An unavailable ghost stays rendered with `aria-disabled` and its reason in the tooltip, so the buttons never move under the cursor.
  - **Disabled:** 50% opacity, `not-allowed` cursor, and still announced.
  - **Key hints:** every action button shows its key in a `key`-style kbd.
- **Outline row:**
  - **Hover:** `chrome-hover`.
  - **Selected:** `row-selected` with `ink-1` 500 text.
  - **Keyboard focus:** a 2px `accent` outline.
  - **Approved and rejected rows** use `ink-2` text; a rejected row is struck through only once it is out of the way (replaced, merged, split or deleted): then it is `ink-3`, with no number and no status colour, and its accessible name ends "Deleted" when it was deleted. An uncovered rejected row can still be restored with A.
  - **Row slot:** a fixed 24px slot at the right of every row shows ✎ when edited and "⋯" on hover, on the selected row and on the focused row, so the text never reflows.
  - **Row menu:** "⋯", a right-click, Shift+F10 or the ContextMenu key opens it on a subtask or other row (on an episode only while it has no subtasks: "Add subtask"). It floats like the video picker (`chrome-field`, 6px radius, the floating shadow), 28px items in 14px text with their key hints, Delete in `rejected` text below a rule; it flips up near the bottom. ↑/↓ move, Enter activates, Esc closes and returns focus to the row. Unavailable items stay with `aria-disabled` and a reason ("Last in Episode 1.2").
  - **Error rows** show the amber ⚠ glyph.
  - The tree is `role=tree` / `treeitem`.
- **Inputs:** `chrome-field` with a `chrome-edge` border, 32px high (36px on sign-in), 16px text in the editor. Frame fields are Mono with an `f` prefix in `ink-2`.
- **Messages:** a tinted background (`error-tint`, `rejected-tint`, `approved-tint`) with the glyph and text in the status color, and the action button at the end.
  - Blocked edit: amber "Extend Episode 2.3 first".
  - Server down: red banner with Retry (eng D14).
  - Damaged reviews file: amber, with the path (eng D8).
- **Save status:**
  - "Saved ✓" in `approved`.
  - "Saving…" in `ink-2`.
  - "Save failed · Retry" in `rejected`.
- **Conflict dialog** (eng D3):
  - Title "Changed elsewhere since you opened it".
  - Body names who saved revision N and when.
  - Buttons: Overwrite (primary), Reload, Cancel.
- **Toast:** `chrome-field`, 6px radius, bottom-left of the video, announced through `aria-live="polite"`. Example: "✓ Approved 2.3.1 · ⌘Z to undo".
- **Sign in:** one form, visible labels, one primary button. The error "Username or password is wrong" in `rejected` sits under the form.

## Do's and Don'ts

- **Do:**
  - Show status as glyph plus word in the editor, as a glyph (word in the accessible name and tooltip) in the outline and zoom strip, and as shape plus color in the lanes.
  - Set every number in Plex Mono, darker than its label.
  - Keep the time axis square (radius 0).
  - Keep pending work the loudest thing on screen.
  - Name the fix in every blocked or error message.
- **Don't:**
  - Use a colored left edge to mark selection or state; use the row tint.
  - Use status colors for anything but status, or tell levels apart by color (lanes do that).
  - Add progress bars, rings or celebratory green fills.
  - Use text glyphs (✓ ⚠) from the font stack; use the SVG sprite.
  - Use uppercase tracked labels, pills, shadows on panels, glows or gradients.

## Motion

- **Approach:** minimal-functional. Only three motions exist (design review D9):
  - The outline scrolls the selection into view: 150ms.
  - The zoom strip slides to the new episode's window: 180ms.
  - Toasts fade in and out: 120ms.
- **Easing:** ease-out, `cubic-bezier(.2, .7, .3, 1)`.
- **Reduced motion:** every motion becomes instant under `prefers-reduced-motion: reduce`.
- **The one authored moment:** the zoom strip sliding to the next episode as J crosses an episode boundary.

## Decisions Log

| Date | Decision | Rationale |
|------|----------|-----------|
| 2026-10-09 | Initial design system created | /design-consultation from the review-screen design and eng reviews, design knowledge (research declined), and one independent Claude-subagent proposal (Codex unavailable) |
| 2026-10-09 | Color conditioning: gray-green chrome, true-neutral stage | Tools vs evidence read instantly; footage colors stay true |
| 2026-10-09 | Done goes quiet | Both independent voices proposed it; "what's left" is where the eye lands |
| 2026-10-09 | Lanes show status by shape; outline and zoom strip by glyph (word in the accessible name and tooltip); editor by glyph plus word | Subtask blocks average ~5px and the outline is 240px; confirmed by the founder (consultation D4, D5 preview) |
| 2026-10-09 | Status glyphs as an SVG sprite | IBM Plex has no ○ ✓ ✕ ⚠ ✎ (verified in the bundled files) |
| 2026-10-09 | "Other" drawn at half height, not hatched | The hatch now means rejected |
| 2026-10-10 | Rejected segments that nothing replaced stay full height and walkable; idle gets a dotted texture | Rejection is reversible, so a rejected segment must stay findable; idle is a label that combines with any status |
| 2026-10-10 | Idle treatment final: centred dots, dark on approved, light elsewhere; outline chip; editor heading | Design review of the editable-decisions plan (DS-1, DS-8, DS-9), approved at its gate |
| 2026-10-11 | Insert, merge and delete live in a row menu and the editor's ghost grid; covered rows lose their number | Steps added from the side panels; numbers match the steps a reviewer sees; an inline row strip would shift the tree on every J/K (plan 2026-10-11 O2, T2) |
| 2026-10-10 | Strike through only replaced rejected rows | An uncovered rejected row is still a live choice (A restores it); striking it read as gone (gate choice T-6) |
| 2026-10-09 | Errors count in the header, not an outline chip | It doesn't fit the 240px outline |
| 2026-10-10 | Play/pause button in the frame bar, click on the video toggles, no overlay | Space alone was undiscoverable; an overlay would cover the footage while paused (investigation D2, chosen by the founder) |
