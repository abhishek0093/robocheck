---
# gstack: design-md-format=spec
name: robocheck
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

# robocheck

## Overview

**Creative North Star:** Color conditioning. Mid-century factories painted machine bodies a calm gray-green so the eye could rest, and put contrast on the point of operation. Here the chrome is the machine body, the video stage is the point of operation, and the loudest things on screen are the footage and the work that's left.

**Memorable thing:** calm certainty. "I always know where I am, what's left, and that nothing I do gets lost." Every rule below serves it.

**Product context:** the review app of robocheck, an open-source tool for checking the subtask labels in LeRobot robot datasets (it began as roboreview, the same app for egocentric factory video). A reviewer checks the subtasks of each episode, often written by a vision-language model or predicted by robocheck's own model, fixes boundaries and descriptions, and approves them for robot training; once the LeRobot import lands, the dataset fixes the episode itself (LeRobot design review D11, 2026-12-18). Until those screens land, the Layout and Shapes rules below describe the current screen, with roboreview's cycle, episode and subtask lanes. Users are annotators and robotics ML engineers in long keyboard-driven sessions on desktop monitors in daylight.

**Mode per surface:**
- **Operate:** the review screen and the sign-in screen. There is no marketing surface.

**Key characteristics:**
- Settled, not exciting: nothing shouts except pending work.
- The blue selection, the blue playhead and the selected segment line up.
- Hollow outlines show what's left, like a 5S shadow board.

Sources: the review-screen design review (D3-D15), its eng review (D1-D14), and this consultation (2026-10-09), with one independent Claude-subagent proposal; the product context also follows the LeRobot design review (2026-12-18).

## Colors

**Strategy:** Restrained. Neutrals carry everything; one cobalt accent; four status colors that appear only beside their glyph and word.

**Light or dark:** fixed by the use scene, not a toggle. Light chrome suits daylight offices. The dark stage surrounds the video so footage reads true. There is no dark mode.

**Two neutral families:**
- **Chrome (tools you operate):** a faint gray-green ramp, from `chrome-field` (inputs: the lightest surface is where you type) through `chrome-ground` (panels) to `chrome-edge` (input and button borders, at least 3:1).
- **Stage (evidence you judge):** mathematically neutral grays, so skin, metal and vests aren't color-shifted.
- Never use a stage gray in the chrome or a chrome tint on the stage.

**Accent:** `accent` marks selection, the playhead and the one primary action per view (Approve; Sign in; Overwrite in the conflict dialog). On the stage use `accent-on-dark`. The selected outline row uses the `row-selected` tint, never a colored edge.

**Status:**
- **Pending:** slate. **Approved:** green. **Rejected:** red. **Error:** amber. A failed attempt borrows the red, always with the word "Failed".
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
- **Status glyphs** (○ ✓ ✕ ⚠ ✎, and ✦ for a model draft) ship as an inline SVG sprite drawn at a 1.5px stroke on a 16px box. IBM Plex has none of these glyphs (verified in the bundled files), and system fallbacks can render ⚠ as a color emoji.

## Layout

- **Desktop only.** The minimum is 1280×800; below that, a full-screen "Widen this window to at least 1280 px to review" notice (design review D11).
- **Three columns** (D3, D11):
  - **1440px and wider:** outline 280, editor 340, and the stage takes the rest.
  - **1280-1439px:** outline 240, editor 300.
  - **Header:** 48px across all three columns.
- **Outline:**
  - Rows are 28px, indented 16px per level. Cycle and other rows show their level word; episode and subtask rows show only their number (`2.3`, `2.3.4`), and the indentation says the level.
  - Every row carries its full name for screen readers.
  - The episode close-out row reads `2.3 · 6/6 decided` with an `A` key hint. The full "Approve episode?" prompt shows in the editor when that row is selected. Deciding the last open subtask approves the episode without it; the toast adds "Episode 2.3 approved: every subtask decided".
- **Stage, top to bottom:**
  - video
  - a 32px frame bar (play/pause button, counter, frame number, key hints); a click on the video also plays or pauses
  - a click on the zoom-strip ruler, a lane gap or inside the selected block moves the playhead, and a drag there or on the playhead's cap scrubs it; either keeps the video playing or paused as it was; while dragging, the caps, line and counter follow the pointer; playback that starts outside the selected segment (Space, the play button, a click on the video, or a move while playing) selects the segment under the playhead and plays it to its end, as a click on it does; paused moves keep the selection
  - three 24px lanes with 4px gaps
  - a one-line lane legend
  - a 64px zoom strip, with a 20px timecode ruler and the selected episode ±5 s; when the playhead leaves it, it turns to the next stretch with the playhead 2% in from the edge it crossed; a sideways swipe or the mouse wheel scrolls it along the video (no slide), and selecting a segment brings back its window
  - hovering a block in the lanes or the zoom strip shows "Subtask 1.2.3 · description", the description cut at 80 characters, "Rejected:" or "Deleted:" in front when it is
  - while the New subtask panel is open, it takes the place of the lanes, the legend and the zoom strip
- **Header:** wordmark, video picker, progress counts, then the error count ("⚠ Errors n", amber, jumps to the next flagged segment), then unsaved count and Save on the right.
- **Overview link and run line:** after the counts, an underlined "Overview" link on episodes of an imported task; beside it, while a background run (a model update, drafting, adding or writing data) is on or has ended unseen, one line of its state ("Reading video 3 of 12"), also a link.
- **Demo:** the demo shows "Demo: 4 label mistakes to find" in `ink-2` where Sign out is.
- **Draft source line:** above the outline, ✦ and "Draft: Model 2" (or "Dataset labels, written by a machine"), with Change until the first edit.
- **Overview page:** covers the review, which stays loaded and inert underneath. One left-aligned column in the order of the loop: title and count with Review next episode, Draft labels with Claude, Train a model on your reviews, Write the labelled dataset, then Model scores, What was wrong in the dataset's labels (only when it came with labels), and Step names as plain tables. For a dataset that came with labels, drafting comes after writing. One primary button: the next step's. The drafting section has the guide, then two radio rows for how to send it (an API key, or the user's own Claude Code), and only the chosen one's fields; while the button is off, an error-tint line right under it says why (what the guide lacks, or another run); for Claude Code, the line to paste in a mono block with Copy. While Claude drafts: Stop beside the button, one line with how many are done and for how long, and a table with a row per episode; a run that could not go on says why in the rejected-tint message there. No charts, no cards. Verdicts are words, never colour alone.
- **New task page:** the same frame as the Overview. Two radio rows (Check labels I already have, Label from scratch), one box for a path or a Hub name with Check, then what was found with only the fields it needs and one primary button that says what it does ("Download 522 MB and add 20 episodes"). Problems are listed one per line in the rejected-tint message. What was typed is kept while the app is open. A Hub repo that holds many datasets gets one more box, with the names as suggestions and Open as the primary button. With more than 200 tasks, a Find a task box stands above the task list, with one line saying how many there are.
- **New task in the picker:** "+ New task" is the first row, 36px, 14px/500 `ink-1`, `chrome-hover` on hover, `chrome-rule` below, and stays at the top with the filters. Not blue: Approve is the review screen's one primary. The empty stage offers it too. The demo has none.
- **Video picker filters:** Dataset, Task and Status. Each time the picker opens, Dataset is the open episode's (All when none is open); the other filters start at All.
- **Video picker rows:** episode, then status word, then "subtasks n/m". A fully decided episode shows ✓ before "Reviewed". An episode a model drafted shows ✦ in `ink-2` before its status word until then (accessible name "Model draft to review"); ✦ is a marker, not a status, so it takes no status colour.
- **Spacing:** a 4px base. Use 16px panel padding, 24px between editor sections and 8px between related controls.

## Elevation & Depth

- Panels are flat tone planes separated by 1px `chrome-rule` edges (`stage-rule` on the stage).
- Only floating things have a shadow: toasts, menus and dialogs, `0 4px 12px rgba(23, 32, 27, .16)`.
- No glows, gradients or nested cards.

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
  - **Failed attempt** (a label, not a status, on subtasks): a solid 3px `rejected-dark` strip along the bottom of the block (4px in the zoom strip) over whatever status shape it has, so it combines with every status, with idle and with selection; a success shows nothing. Zoom-strip label "✓ 1.1.2 Failed" with the word in `rejected-dark`; legend swatch the strip on `stage-lane`. Outline: a "Failed" chip with a 1px solid `rejected` border, 2px radius, 14px `rejected` text, after the number. Editor: an Outcome row under Length ("Failed attempt" in that chip, or "Success" or "Not rated" in `ink-2`) with a secondary "Failed F" toggle (`aria-pressed`; pressed is `rejected-tint` with a `rejected` border and text), and "Original outcome: ~~Failed attempt~~" under the frames once the reviewer changes the model's verdict. Names: "Failed: <text>" on blocks, "…, failed attempt" at the end of outline rows.
  - **Error:** a hollow `lane-error` outline.
  - **Selected:** a 2px `accent-on-dark` outline outside the block.
  - **Playhead cap:** a 10×8px downward pentagon in `accent-on-dark`, square-cornered, on top of the playhead line: above the first lane (the lanes' top padding is 12px for it) and in the lower 8px of the zoom ruler. Its hit box is 16×12px with a grab cursor.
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
  - **Row menu:** "⋯", a right-click, Shift+F10 or the ContextMenu key opens it on a subtask or other row, and on an episode with something to offer: "Move into Cycle 1" on the first episode of a cycle (the cycle just before) or "Move into Cycle 3" on the last (the cycle just after), and "Add subtask" on a live episode with no subtasks. Items that only apply to some rows (Restore, Move into …) appear only there; the standing items (Merge with next) stay visible but disabled, with their reason. It floats like the video picker (`chrome-field`, 6px radius, the floating shadow), 28px items in 14px text with their key hints, Delete in `rejected` text below a rule; it flips up near the bottom. ↑/↓ move, Enter activates, Esc closes and returns focus to the row. Unavailable items stay with `aria-disabled` and a reason ("Last in Episode 1.2").
  - **Error rows** show the amber ⚠ glyph.
  - **Hide deleted:** while any deleted segment can be hidden, a 13px `ink-2` link under the chips, right-aligned,
    reads "Hide deleted (n)" or "Show deleted (n)". Hidden deleted rows leave the outline only (the zoom strip and
    lanes keep their thin bars); a deleted parent that still holds a visible row stays. Remembered per browser.
  - **Left out by import** (design DR5): each label the import could not show (`imports/<video_id>.<source>.skipped.json`)
    is an outline row at its time position, one level in under an open row and hidden under a collapsed one; labels
    wholly outside the episode sit at the top or the bottom. `ink-3` text, never struck through, a "left out" tag in
    the idle-chip style (1px dotted `ink-3`, 2px radius) and the reason: "f312 · Grasp the cup · too short (0.03 s)"
    or "f610 · Release · outside episode". Not a segment: no status, number or menu, and J/K, N and ↑/↓ pass it by;
    a click moves the playhead there. Its accessible name ends "Left out by import". "Hide left out (n)" / "Show left
    out (n)" sits beside "Hide deleted (n)", shown by default and remembered per browser.
- **Label mistake line** (design DR10/DR11): one 14px `ink-2` line under the "From <model>" line of every subtask, never
  amber and never a status glyph: "Label mistake: Wrong name (from your edit) · Change T", "Label mistake: None", "Label
  mistake: Out of order (set by you)", "Not decided yet" for an undecided step, and "Wrong name (from your edit), not
  decided yet" for a pending step already renamed. Change or T opens a row-menu list: "From your edits · <what the
  edits say>", a rule, then Wrong name, Invented, Missed, Boundary, Out of order, None. A choice is one undoable edit;
  the toast reads "Label mistake on 1.3: Out of order · ⌘Z to undo". Esc returns focus where it was.
- **Name list** (design review 2026-12-22, D28-D33): a WAI-ARIA 1.2 combobox (list autocomplete, manual selection)
  on a subtask's name box and the New subtask panel's field. Focus stays in the box.
  - Opens on E or a click in the box, never on J/K or when the app moves focus there (↓ opens it then). It never
    opens when the task has no names.
  - Two groups under `.group-name`-style headers (14px `ink-2` 500): "This episode", then "Other episodes of this
    task" (the task's predictions and saved reviews). A name appears once, in the first group it belongs to; most
    used first, ties A-Z. Unfiltered while the box holds the saved name; then a case-insensitive substring filter.
  - Row: the name in 14/20 Sans `ink-1`, the match at 500, two lines then "…" (full name in `title` and the option's
    name "pick trash, used 12 times"); the count right-aligned in Plex Mono 14 `ink-2`. Keyboard highlight
    `row-selected` with 500; hover `chrome-hover`.
  - A typed name that is not on the list adds a notice row after a `menu-rule`: `New name "<typed>" · ⏎` in 14px
    `ink-2`, not selectable, announced politely.
  - Keys: typing filters and clears the highlight; ↓/↑ move it (none until ↓; ↑ on the first row back to none);
    Enter picks the highlighted name, else does what Enter did; the first Esc closes the list and keeps the text, the
    next does what Esc did; Tab closes it and goes on.
  - A pick in the editor saves that name at once and leaves the box (one edit, one ⌘Z; picking the current name
    changes nothing); in the panel it only fills the field, and Add stays its own step.
  - The surface is the row menu's (`chrome-field`, 1px `chrome-rule`, 6px radius, the floating shadow), as wide as
    the field (480px at most in the panel), 240px at most then it scrolls, 2px under the field, flipping above near
    the window bottom.
- **Timeline menus:** a right-click on a block in the lanes or the zoom strip opens that segment's row menu (selected,
  not played). A right-click or double-click between blocks opens the gap menu at the pointer, in the row menu's
  style: "Add subtask · f1,690–f1,733 (1.43 s)" over exactly the gap (from the block before to the block after,
  blocks of any status that are drawn full height, inside the parent) and "Mark it idle". Where the level has no
  parent there, it offers the missing parent instead: "Add episode · f3,971–f5,558 (52.90 s)" inside a cycle with
  no episode, "Add cycle · f…–f…" outside every cycle (the "Cycle + other" lane lists Add cycle, then Add other
  segment and Mark it idle). Only when nothing can be added (a rejected block still drawn there) does one disabled
  item give the reason ("No episode here; subtasks live inside episodes").
- **New subtask panel** (plan 2026-10-11 #1): opened by Add above / below and `+`; nothing changes until Add.
  - A chrome surface (`chrome-field`, 1px `chrome-rule` top edge, radius 0, no shadow), role="dialog", docked under
    the frame bar. Rows: the title ("New subtask in Episode 1.2", 16/24 600) with Cancel Esc; a stage strip (the
    zoom strip's 64px, ruler and colours) spanning the step before to the step after; the facts line ("Start
    f1,992 · End f2,083 · 3.03 s · Cuts 1.03 s from 1.2.3"); the description input with "Add subtask ⏎"
    (primary); a 13px key hint.
  - In the strip, each neighbour is drawn at the span it keeps, labelled there; the part the new step takes is the
    same block under a 55% `stage-well` dim (never a hatch: hatch means rejected). The new step is drawn as the
    pending block it becomes plus the selection outline, labelled "New", with drag handles. Before anything is
    marked: an `accent-on-dark` tick at a single mark and the line "Mark the new step: [ on its first frame, ]
    after its last, or drag across the strip"; Add stays rendered with `aria-disabled` and the reason.
  - Refusals (a neighbour would lose its last frame, an empty span) show as the amber blocked message inside the
    panel; it stays open. While it is open, the outline and the editor are inert at 50% opacity.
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
  - The zoom strip slides to the new episode's window, or to the next stretch when the playhead leaves it: 180ms. A scroll moves it with the fingers, without the slide.
  - Toasts fade in and out: 120ms.
- **Easing:** ease-out, `cubic-bezier(.2, .7, .3, 1)`.
- **Reduced motion:** every motion becomes instant under `prefers-reduced-motion: reduce`.
- **The one authored moment:** the zoom strip sliding to the next episode as J crosses an episode boundary.

## Decisions Log

| Date | Decision | Rationale |
|------|----------|-----------|
| 2026-12-31 | The Overview follows the loop, and its one primary button is the next step | The app now goes from raw videos to a labelled dataset; a newcomer should see one thing to do next (founder, 2026-12-31) |
| 2026-12-30 | New task: first row of the picker and on the empty stage; two choices first, then one box for a path or a Hub name | A reviewer who wants to add a task should see how (founder, 2026-12-30) |
| 2026-12-25 | Overview page with the Update model button, one per task, opened from the header; tables only | The app's point is that the model learns from the fixes; a rough overview of the label mistakes is enough (founder, 2026-12-25) |
| 2026-12-25 | LeRobot episodes are locked; Next episode ⇧J; a draft source line that can be switched until the first edit | The dataset fixes an episode's bounds and task; a task is reviewed in one sitting; the reviewer must know whose labels they start from (autoplan 2026-12-25) |
| 2026-12-25 | The demo has no sign-in and says it trains nothing | A visitor should be fixing a label within a minute (founder, 2026-12-25) |
| 2026-12-22 | Name list on a subtask's name box and the New subtask panel's field: this episode's names, then the task's, most used first; opens on E or a click; manual highlight; two-step Esc; a "New name" notice | One spelling per step across audits, training data and sidecars (eng D24/D25; design review 2026-12-22 D28-D33, founder) |
| 2026-12-22 | Label mistake line and Change list on every subtask (T); left-out import labels as outline rows | Each change to a dataset's labels needs an error type for the audit, and labels the import could not show must stay visible (design review 2026-12-18 DR5, DR10, DR11) |
| 2026-10-09 | Initial design system created | /design-consultation from the review-screen design and eng reviews, design knowledge (research declined), and one independent Claude-subagent proposal (Codex unavailable) |
| 2026-10-09 | Color conditioning: gray-green chrome, true-neutral stage | Tools vs evidence read instantly; footage colors stay true |
| 2026-10-09 | Done goes quiet | Both independent voices proposed it; "what's left" is where the eye lands |
| 2026-10-09 | Lanes show status by shape; outline and zoom strip by glyph (word in the accessible name and tooltip); editor by glyph plus word | Subtask blocks average ~5px and the outline is 240px; confirmed by the founder (consultation D4, D5 preview) |
| 2026-10-09 | Status glyphs as an SVG sprite | IBM Plex has no ○ ✓ ✕ ⚠ ✎ (verified in the bundled files) |
| 2026-10-09 | "Other" drawn at half height, not hatched | The hatch now means rejected |
| 2026-10-10 | Rejected segments that nothing replaced stay full height and walkable; idle gets a dotted texture | Rejection is reversible, so a rejected segment must stay findable; idle is a label that combines with any status |
| 2026-10-10 | Idle treatment final: centred dots, dark on approved, light elsewhere; outline chip; editor heading | Design review of the editable-decisions plan (DS-1, DS-8, DS-9), approved at its gate |
| 2026-10-12 | An episode moves into the neighbouring cycle from its row menu ("Move into Cycle 1", only where it works); cycle and episode edges share boundaries like subtasks | The founder had to move two cycle edges in the right order to fix an episode in the wrong cycle; "don't clutter the UI" (founder, autoplan 2026-10-12) |
| 2026-10-12 | Timeline clicks and drags move the playhead (ruler, gaps, inside the selected block, a playhead cap) and keep the play state; the zoom strip follows the playhead and scrolls sideways; hover titles carry the number | Reviewers could not reach an instant inside a long segment without replaying it, and the playhead left the zoom strip during playback (founder, autoplan 2026-10-12, keep-play-state chosen at the gate) |
| 2026-10-11 | New steps are marked in the New subtask panel under the video; right-click or double-click a gap to fill it | The automatic 2 s cut from (approved) neighbours confused reviewers; the panel shows both neighbours and what each loses before anything changes, and uses the main video (one decoder) (founder, plan 2026-10-11, gate approved as-is) |
| 2026-10-18 | Wordmark and page title renamed from egoreview to roboreview | The project is the whole robot-data loop (download, model, review, export, report, retrain), not only egocentric review (founder, autoplan 2026-10-18) |
| 2026-12-18 | Wordmark and page title renamed from roboreview to robocheck | The repo now checks subtask labels in LeRobot datasets; roboreview stays the egocentric demo (founder, repo name chosen 2026-12-18) |
| 2026-12-19 | Playback selects what it plays: starting outside the selected segment selects the segment under the playhead and plays it to its end; paused moves keep the selection for [ and ] | Playing on past a subtask's end left the editor, outline and lane outline on the previous subtask while later ones played (founder, QA 2026-12-19) |
| 2026-12-20 | Deciding an episode's last open subtask (approved or rejected) approves the episode; the toast says so and one undo reverts both | Reviewers approved every subtask and missed the separate episode approval, so their steps never exported (founder, QA 2026-12-20, chose "all decided" over "all approved") |
| 2026-12-20 | Failed attempts: a red strip along the bottom of the block, a "Failed" chip in the outline, an Outcome row with a Failed toggle on key F in the editor | Reviewers need to see which attempts the model rated failed and to correct them (founder, 2026-12-19 look, built 2026-12-20); a label like idle, not a status, so a failed attempt can still be approved and exported |
| 2026-12-19 | Video picker marks: ✦ (ink-2) on episodes a model drafted until every step is decided, then ✓ before Reviewed | Reviewers asked to see at a glance which episodes have AI predictions to approve or reject and which are done (founder, 2026-12-19); a status colour beside its glyph and word, as everywhere else |
| 2026-10-11 | Selecting a segment plays exactly the segment; no dimmed padding in the zoom strip | The 1 s lead-in and 0.5 s run-on (D13) made a new step look like it began inside the previous one and left the playhead in the next one (founder, 2026-10-11) |
| 2026-10-11 | Insert, merge and delete live in a row menu and the editor's ghost grid; covered rows lose their number | Steps added from the side panels; numbers match the steps a reviewer sees; an inline row strip would shift the tree on every J/K (plan 2026-10-11 O2, T2) |
| 2026-10-10 | Strike through only replaced rejected rows | An uncovered rejected row is still a live choice (A restores it); striking it read as gone (gate choice T-6) |
| 2026-10-09 | Errors count in the header, not an outline chip | It doesn't fit the 240px outline |
| 2026-10-10 | Play/pause button in the frame bar, click on the video toggles, no overlay | Space alone was undiscoverable; an overlay would cover the footage while paused (investigation D2, chosen by the founder) |
