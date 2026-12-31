import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ApiError, api } from "./api";
import { closedEpisodes, editNotes, emptyEpisode, hasRowMenu, moveTargets, nextSibling, PUSH_LEVELS, segmentName } from "./blocks";
import { ConflictDialog, KeyListDialog, LeavePrompt } from "./Dialogs";
import { EditQueue } from "./editQueue";
import { Editor, type EditorHandle } from "./Editor";
import { Glyph } from "./Glyph";
import { formatFrame } from "./frames";
import { Header, type SaveState } from "./Header";
import { History } from "./history";
import { actionFor, EDIT_ACTIONS, type Action } from "./keys";
import { InsertPanel, type InsertPanelHandle } from "./InsertPanel";
import { addRange, besidePanel, byId, firstChild, gapOffers, idlePlacement, insertAction, markDraft, nextEpisode, nextPending, step,
  type Draft, type Gap, type PanelContext } from "./nav";
import { EMPTY_FORM, NewTask } from "./NewTask";
import { Overview } from "./Overview";
import { runText } from "./overviewText";
import { Outline } from "./Outline";
import { RowMenu, type MenuItem } from "./RowMenu";
import { Stage, type PlayerHandle, type TimelinePoint } from "./Stage";
import { derivedText, MISTAKE_CHOICES, MISTAKE_NAMES } from "./mistakes";
import { episodeNames } from "./names";
import { LEVEL_NAMES, type DraftVersion, type Edit, type ErrorType, type ReviewFile, type RunState, type Segment, type Skipped, type Snapshot,
  type VideoItem, type WalkLevel } from "./types";

type Load = { kind: "none" } | { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready" };
/** A toast label, or one written after the edit so it can use the new numbers (design H2). */
type Label = string | ((after: Snapshot, before: Snapshot) => string);
interface EditOptions {
  atPlayhead?: boolean; // refusals go to the toast (DX-10)
  focusText?: boolean; // a mouse insert or merge: name the step next (design H1)
  panel?: boolean; // the New subtask panel's add: refusals show in the panel, success closes it
  play?: boolean; // select and play the added segment
  focus?: string; // what undo and redo select, when it is not the segment the edit names
}
/** The New subtask panel while it is open (plan 2026-10-11 #1). */
interface InsertState { ctx: PanelContext; draft: Draft; text: string; error: string | null; busy: boolean; title: string }
type Conflict = { revision: number; saved_by: string | null; saved_at: string | null };


export function Review({ user, demo, onSignOut }: { user: string; demo: number | null; onSignOut: () => void }) {
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [pickerOpen, setPickerOpen] = useState(true);
  const [videoId, setVideoId] = useState<string | null>(null);
  const [load, setLoad] = useState<Load>({ kind: "none" });
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [startFrame, setStartFrame] = useState(0);
  const [taskNames, setTaskNames] = useState<[string, number][]>([]); // the task's other episodes' step names
  const [skipped, setSkipped] = useState<Skipped[]>([]); // the labels the import left out (design DR5)
  const [selected, setSelected] = useState<string | null>(null);
  const [chip, setChip] = useState<WalkLevel>("subtask");
  const [unsaved, setUnsaved] = useState(0);
  const [saveState, setSaveState] = useState<SaveState>({ kind: "idle" });
  const [conflict, setConflict] = useState<Conflict | null>(null);
  const [leaving, setLeaving] = useState<{ go: () => void } | null>(null); // where to, once unsaved work is settled
  const [drafts, setDrafts] = useState<DraftVersion[]>([]);
  const [locked, setLocked] = useState(false);
  const [draftMenu, setDraftMenu] = useState<DOMRect | null>(null);
  const [blocked, setBlocked] = useState<string | null>(null);
  const [serverDown, setServerDown] = useState<string | null>(null);
  const [toast, setToast] = useState<{ text: string; n: number } | null>(null);
  const [showKeys, setShowKeys] = useState(false);
  const [loop, setLoop] = useState(false);
  const [playhead, setPlayhead] = useState(0);

  const history = useRef<History<Snapshot> | null>(null);
  const docRef = useRef<ReviewFile | null>(null);
  const baseRevision = useRef(0);
  const labels = useRef(new WeakMap<Edit, Label>());
  const options = useRef(new WeakMap<Edit, EditOptions>());
  const snapRef = useRef<Snapshot | null>(null);
  const chipRef = useRef<WalkLevel>("subtask");
  // A mouse insert or merge is on its way to the server: letter keys typed for its name must not fire shortcuts.
  const naming = useRef(false);
  const [menu, setMenu] = useState<{ id: string; anchor: DOMRect; align?: "start" } | null>(null);
  const [gapMenu, setGapMenu] = useState<{ anchor: DOMRect; items: MenuItem[] } | null>(null);
  // The label mistake Change list (DR10): its subtask, under the line's Change button; focus goes back where it was.
  const [mistakeMenu, setMistakeMenu] = useState<{ id: string; anchor: DOMRect; back: HTMLElement | null } | null>(null);
  const [insert, setInsert] = useState<InsertState | null>(null);
  const insertRef = useRef<InsertState | null>(null);
  insertRef.current = insert;
  const panelRef = useRef<InsertPanelHandle>(null);
  const appRef = useRef<HTMLDivElement>(null);
  // A bounds edit on its way to the server, drawn and played at once; only its own answer clears it (#2, F3). The ref
  // is read by [ and ] pressed before the next render; the state draws it.
  type Inflight = { edit: Edit; id: string; start: number; end: number } | null;
  const [inflight, setInflightState] = useState<Inflight>(null);
  const inflightRef = useRef<Inflight>(null);
  const setInflight = useCallback((next: Inflight | ((cur: Inflight) => Inflight)) => {
    inflightRef.current = typeof next === "function" ? next(inflightRef.current) : next;
    setInflightState(inflightRef.current);
  }, []);
  const player = useRef<PlayerHandle>(null);
  const editor = useRef<EditorHandle>(null);
  const playheadRef = useRef(0);
  const selectedRef = useRef<string | null>(null);
  selectedRef.current = selected;
  chipRef.current = chip;

  const doc = snap?.doc ?? null;
  const view = snap?.view ?? null;
  const segs = useMemo(() => (doc ? byId(doc) : new Map<string, Segment>()), [doc]);
  const sel = selected ? segs.get(selected) ?? null : null;
  const stepNames = useMemo(() => (doc ? episodeNames(doc) : []), [doc]);
  const names = useMemo(() => ({ here: stepNames, task: taskNames }), [stepNames, taskNames]);
  const shownSel = sel && inflight?.id === sel.id ? { ...sel, start_frame: inflight.start, end_frame: inflight.end } : sel;

  const say = useCallback((text: string) => setToast((t) => ({ text, n: (t?.n ?? 0) + 1 })), []);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(timer);
  }, [toast]);

  const select = useCallback((id: string | null, play = true) => {
    setSelected(id);
    setBlocked(null);
    const s = id && docRef.current ? docRef.current.segments.find((x) => x.id === id) : null;
    if (s && play) player.current?.playSegment(s);
  }, []);

  // The Overview lies over the review, which stays loaded, unsaved edits and undo included.
  const [overview, setOverview] = useState<string | null>(null); // its task
  const [adding, setAdding] = useState(false); // the New task page, which lies there too
  const [newForm, setNewForm] = useState(EMPTY_FORM);
  const [update, setUpdate] = useState<RunState | null>(null); // the last model update
  const [unseen, setUnseen] = useState(false); // it ended while the Overview was closed
  const running = update?.status === "running";

  const [videosError, setVideosError] = useState<string | null>(null);
  const refreshVideos = useCallback(() => api.videos()
    .then((v) => { setVideos(v); setVideosError(null); })
    .catch((err: unknown) => setVideosError(err instanceof Error ? err.message : String(err))), []);
  useEffect(() => { void refreshVideos(); }, [refreshVideos]);

  // A run goes on when the app is closed, so ask for one at the start, and follow it while it is on.
  useEffect(() => {
    if (!running) {
      void api.run().then((r) => r?.status === "running" && setUpdate(r)).catch(() => {});
      return;
    }
    const timer = window.setInterval(() => void api.run().then(setUpdate).catch(() => {}), 2000);
    return () => clearInterval(timer);
  }, [running]);
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) {
      if (!overview && !(adding && update?.kind === "add")) setUnseen(true);
      void refreshVideos(); // new drafts
    }
    wasRunning.current = running;
  }, [running, overview, adding, update?.kind, refreshVideos]);
  const cover = useCallback(() => {
    editor.current?.commitText();
    player.current?.pause();
    setUnseen(false);
    setPickerOpen(false);
  }, []);
  const openOverview = useCallback((key: string) => { cover(); setAdding(false); setOverview(key); }, [cover]);
  const closeOverview = useCallback(() => {
    setOverview(null);
    requestAnimationFrame(() => document.getElementById("overview-link")?.focus());
  }, []);
  const openNew = useCallback(() => { cover(); setAdding(true); }, [cover]);
  const closeNew = useCallback(() => {
    setAdding(false);
    requestAnimationFrame(() => document.getElementById("picker")?.focus());
  }, []);

  const show = useCallback((s: Snapshot) => {
    docRef.current = s.doc;
    snapRef.current = s;
    setSnap(s);
    setUnsaved(history.current?.unsaved ?? 0);
  }, []);

  const queue = useMemo(() => new EditQueue({
    apply: api.apply,
    current: () => docRef.current!,
    applied: ({ changed, ...s }, edit) => {
      const opts = options.current.get(edit) ?? {};
      setInflight((cur) => (cur?.edit === edit ? null : cur));
      if (opts.panel) setInsert(null);
      if (!changed) { naming.current = false; return; } // a no-op (say a second A): no undo step, no toast (ENG-10)
      const before = snapRef.current;
      const raw = labels.current.get(edit) ?? "Change";
      const said = typeof raw === "function" ? (before ? raw(s, before) : "Change") : raw;
      const closed = before && closedEpisodes(before, s, "id" in edit ? edit.id : null);
      const label = closed ? `${said} · ${closed}` : said;
      const old = new Set(before?.doc.segments.map((x) => x.id) ?? []);
      const added = s.doc.segments.find((x) => !old.has(x.id));
      history.current?.push(s, label, opts.focus ?? ("id" in edit ? edit.id : added?.id ?? null));
      show(s);
      setBlocked(null);
      say(`${label} · ⌘Z to undo`);
      if (added && edit.op === "add") {
        if (opts.play) select(added.id);
        else setSelected(added.id);
      }
      if (added && edit.op === "merge") select(added.id);
      if (edit.op === "delete" && before) {
        // The selection moves on to the next item of the walk, else the previous one (design M1).
        const walk = before.view.walk[chipRef.current], still = new Set(s.view.walk[chipRef.current]);
        const at = walk.indexOf(edit.id);
        const next = walk.slice(at + 1).find((id) => still.has(id)) ?? walk.slice(0, Math.max(at, 0)).reverse().find((id) => still.has(id));
        if (next) select(next);
      }
      if (opts.focusText) requestAnimationFrame(() => { editor.current?.focusText(); naming.current = false; });
      else naming.current = false;
    },
    blocked: (message, edit) => {
      naming.current = false;
      setInflight((cur) => (cur?.edit === edit ? null : cur));
      const opts = options.current.get(edit);
      if (opts?.panel) setInsert((i) => i && { ...i, busy: false, error: message });
      else if (opts?.atPlayhead) say(message);
      else setBlocked(message);
    },
    failed: (message, edit) => {
      naming.current = false;
      setInflight((cur) => (cur?.edit === edit ? null : cur));
      setInsert((i) => i && { ...i, busy: false });
      setServerDown(message === "Server not responding" ? "server not responding" : message);
    },
    signedOut: () => {},
  }), [show, say, select]);

  const waitForQueue = useCallback(async () => {
    while (queue.busy && !queue.stopped) await new Promise((r) => setTimeout(r, 20));
  }, [queue]);

  const opening = useRef(0); // the latest open: a slower answer to an earlier one is dropped
  const doOpen = useCallback(async (id: string, draft?: string) => {
    const turn = ++opening.current;
    queue.clear();
    naming.current = false;
    setInflight(null);
    setInsert(null);
    setGapMenu(null);
    setServerDown(null);
    setBlocked(null);
    setConflict(null);
    setLeaving(null);
    setDraftMenu(null);
    setPickerOpen(false);
    setVideoId(id);
    setLoad({ kind: "loading" });
    setSnap(null);
    try {
      const { start_frame, names, skipped: left, drafts: versions, locked: fixed, ...s } = await api.open(id, draft);
      if (turn !== opening.current) return;
      setDrafts(versions);
      setLocked(fixed);
      setStartFrame(start_frame);
      setTaskNames(names);
      setSkipped(left);
      history.current = new History(s);
      baseRevision.current = s.doc.revision;
      setSaveState({ kind: "idle" });
      show(s);
      setLoad({ kind: "ready" });
      setChip(s.view.counts.subtask[1] > 0 ? "subtask" : s.view.counts.episode[1] > 0 ? "episode" : "cycle");
      setSelected(s.view.first_pending ?? s.view.walk.subtask[0] ?? s.doc.segments[0]?.id ?? null);
    } catch (err) {
      if (turn !== opening.current) return;
      history.current = null;
      docRef.current = null;
      setLoad({ kind: "error", message: (err as Error).message });
    }
  }, [queue, show]);

  /** Leave the open review: what was typed is sent first, and unsaved work asks before it is lost. */
  const leave = useCallback(async (go: () => void) => {
    editor.current?.commitText();
    await waitForQueue();
    if ((history.current?.unsaved ?? 0) === 0 && !queue.stopped) return go();
    setPickerOpen(false);
    setLeaving({ go });
  }, [queue, waitForQueue]);

  const openVideo = useCallback((id: string) => {
    if (id === videoId && load.kind === "ready") return setPickerOpen(false);
    void leave(() => void doOpen(id));
  }, [videoId, load.kind, doOpen, leave]);

  /** New episodes are in: open the first, and over it the Overview when they are to be labelled from scratch. */
  const land = useCallback((run: RunState) => {
    setAdding(false);
    setUnseen(false);
    setNewForm(EMPTY_FORM);
    void refreshVideos();
    void leave(() => {
      if (run.first) void doOpen(run.first);
      if (run.how === "scratch") openOverview(run.key);
    });
  }, [doOpen, leave, openOverview, refreshVideos]);
  const openRun = useCallback(() => {
    if (!update) return;
    if (update.kind !== "add") return openOverview(update.key);
    if (update.status === "done" && !update.refused?.length) return land(update);
    openNew();
  }, [update, land, openNew, openOverview]);

  // An episode opened before it had any labels gets its first draft when one is written; nothing of the reviewer's is lost.
  const [drafted, setDrafted] = useState<string | null>(null); // the open episode that just got one
  const bare = doc !== null && load.kind === "ready" && doc.revision === 0 && doc.prediction_set === null && unsaved === 0;
  const nowDrafted = bare && (videos.find((v) => v.video_id === videoId)?.drafted ?? false);
  useEffect(() => {
    if (!nowDrafted || !videoId || queue.busy) return;
    setDrafted(videoId);
    void doOpen(videoId);
  }, [nowDrafted, videoId, queue, doOpen]);

  // Closing the tab with unsaved changes asks the browser's leave prompt (design D4).
  useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if ((history.current?.unsaved ?? 0) > 0 || queue.busy || queue.stopped) e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [queue]);

  // ---------------------------------------------------------------- edits, undo, save

  const ready = load.kind === "ready" && doc !== null;
  const editsPaused = serverDown !== null;

  const edit = useCallback((e: Edit, label: Label, opts: EditOptions = {}): boolean => {
    if (!docRef.current) return false;
    labels.current.set(e, label);
    options.current.set(e, opts);
    if (!queue.push(e)) {
      setServerDown((m) => m ?? "server not responding");
      return false;
    }
    if (e.op === "set_bounds") setInflight({ edit: e, id: e.id, start: e.start_frame, end: e.end_frame });
    if (opts.focusText) naming.current = true; // only once queued: a refused push must not leave keys ignored
    return true;
  }, [queue]);

  const nameOf = useCallback((s: Segment) => (snap ? segmentName(snap.view, s) : LEVEL_NAMES[s.level]), [snap]);

  const undoRedo = useCallback((which: "undo" | "redo") => {
    const h = history.current;
    if (!h) return;
    if (queue.busy || queue.stopped) return say("Wait for the last change to reach the server");
    const before = h.current;
    const entry = which === "undo" ? h.undo() : h.redo();
    if (!entry) return say(which === "undo" ? "Nothing to undo" : "Nothing to redo");
    show(h.current);
    say(`${which === "undo" ? "Undid" : "Redid"}: ${entry.label}`);
    // Back to the segment the change acted on, when it exists in the restored document (design M1).
    const has = (id: string | null | undefined) => h.current.doc.segments.some((x) => x.id === id);
    if (entry.focus && has(entry.focus)) return select(entry.focus, false);
    if (has(selectedRef.current)) return;
    // The selected segment went with the change (an undone add): the nearest one of the walk takes its place.
    const gone = before.doc.segments.find((x) => x.id === selectedRef.current)?.start_frame ?? 0;
    const starts = byId(h.current.doc);
    const away = (id: string) => Math.abs((starts.get(id)?.start_frame ?? 0) - gone);
    select([...h.current.view.walk[chipRef.current]].sort((a, b) => away(a) - away(b))[0] ?? null, false);
  }, [queue, say, select, show]);

  const saving = useRef(false);
  const save = useCallback(async (overwrite = false): Promise<boolean> => {
    const h = history.current;
    if (!docRef.current || !h) return false;
    editor.current?.commitText(); // ⌘S while typing a description saves what was typed
    if (saving.current) return false; // one save at a time: a held or repeated ⌘S must not conflict with itself
    saving.current = true;
    setConflict(null);
    setSaveState({ kind: "saving" });
    try {
      if (queue.stopped) { // the change the server never got is part of what is being saved
        setServerDown(null);
        queue.retry();
      }
      await waitForQueue();
      if (history.current !== h) return false; // another video was opened meanwhile
      if (queue.stopped) {
        setSaveState({ kind: "failed", message: "Your last change has not reached the server" });
        return false;
      }
      // The entry being saved: edits made while the save is in flight must not be overwritten by its answer.
      const entry = h.currentEntry;
      const s = await api.save(entry.value.doc, baseRevision.current, overwrite);
      if (history.current !== h) return true; // another video was opened meanwhile
      baseRevision.current = s.doc.revision;
      h.markSaved(s, entry);
      show(h.current);
      setSaveState({ kind: "saved" });
      void refreshVideos();
      return true;
    } catch (err) {
      const e = err as ApiError;
      const detail = e.detail as { conflict?: Conflict } | undefined;
      if (e.status === 409 && detail?.conflict) {
        setConflict(detail.conflict);
        setSaveState({ kind: "idle" });
      } else if (e.status !== 401) {
        setSaveState({ kind: "failed", message: e.message });
      }
      return false;
    } finally {
      saving.current = false;
    }
  }, [queue, waitForQueue, show, refreshVideos]);

  const current = videos.find((v) => v.video_id === videoId) ?? null;
  const following = useMemo(() => (current ? nextEpisode(videos, current) : null), [videos, current]);
  /** Save this review, then open the task's next episode to review; a failed save stays here. */
  const openNext = useCallback(async () => {
    if (!following) return say("No other episode of this task is left to review");
    const from = history.current;
    editor.current?.commitText();
    await waitForQueue();
    if (((history.current?.unsaved ?? 0) > 0 || queue.stopped) && !(await save())) return;
    if (history.current === from) void doOpen(following.video_id);
  }, [doOpen, following, queue, save, say, waitForQueue]);

  // ---------------------------------------------------------------- keys

  const nextError = useCallback(() => {
    const d = docRef.current;
    if (!d) return;
    const flagged = d.segments.filter((s) => s.validation_error).sort((a, b) => a.start_frame - b.start_frame);
    const at = sel?.start_frame ?? -1;
    const next = flagged.find((s) => s.start_frame > at || (s.start_frame === at && s.id !== sel?.id)) ?? flagged[0];
    if (next) select(next.id);
  }, [sel, select]);

  // [ ] + S I act on the frame being shown, or the one a step is heading to: the playhead state only catches up
  // when that seek settles, so a key pressed right after an arrow step would use the old frame.
  const here = useCallback(() => player.current?.frame() ?? playheadRef.current, []);

  // Toast labels written after the edit, so they use the new numbers and name what else moved (design H2, M4).
  const addedLabel = useCallback((after: Snapshot, before: Snapshot) => {
    const old = new Set(before.doc.segments.map((x) => x.id));
    const added = after.doc.segments.find((x) => !old.has(x.id));
    if (!added) return "Added a step";
    return [`Added ${segmentName(after.view, added)}`, ...editNotes(before, after, new Set([added.id]))].join(" · ");
  }, []);

  const moveLabel = useCallback((s: Segment) => (after: Snapshot, before: Snapshot) =>
    [`Moved ${segmentName(after.view, s)}`, ...editNotes(before, after, new Set([s.id]))].join(" · "), []);

  /** Open the New subtask panel: the keys drive its draft and the video until Add or Esc (plan 2026-10-11 #1). */
  const openPanel = useCallback((ctx: PanelContext, draft: Draft) => {
    const parent = ctx.parentId ? docRef.current?.segments.find((x) => x.id === ctx.parentId) : undefined;
    setMenu(null);
    setGapMenu(null);
    setBlocked(null);
    setInsert({ ctx, draft, text: "", error: null, busy: false,
      title: `New ${ctx.level === "subtask" ? "subtask" : "other segment"}${parent ? ` in ${nameOf(parent)}` : ""}` });
    requestAnimationFrame(() => panelRef.current?.focus());
  }, [nameOf]);

  const closePanel = useCallback(() => {
    setInsert(null);
    const s = shownSel;
    player.current?.setRange(s && { id: s.id, start: s.start_frame, end: s.end_frame });
  }, [shownSel]);

  // Space plays the marked span, or plays on freely until one is marked.
  const draftStart = insert?.draft.start ?? null, draftEnd = insert?.draft.end ?? null, panelOpen = insert !== null;
  useEffect(() => {
    if (!panelOpen) return;
    player.current?.setRange(draftStart !== null && draftEnd !== null ? { id: "draft", start: draftStart, end: draftEnd } : null);
  }, [panelOpen, draftStart, draftEnd]);

  // Outline and editor are out of reach while the panel is open (design DS-7).
  useLayoutEffect(() => {
    for (const el of appRef.current?.querySelectorAll<HTMLElement>(":scope > .outline, :scope > aside.editor") ?? []) el.inert = panelOpen;
  }, [panelOpen, ready]);

  // When the panel closes, keyboard focus returns to the selected row, as after the row menu, unless something took
  // it first (an Add without a name focuses the description).
  const panelWasOpen = useRef(false);
  useEffect(() => {
    if (panelWasOpen.current && !panelOpen) {
      requestAnimationFrame(() => {
        if (document.activeElement && document.activeElement !== document.body) return;
        const id = selectedRef.current;
        if (id) document.querySelector<HTMLElement>(`.row[data-id="${CSS.escape(id)}"]:not(.closeout)`)?.focus();
      });
    }
    panelWasOpen.current = panelOpen;
  }, [panelOpen]);

  const addFromPanel = useCallback(() => {
    const i = insertRef.current;
    if (!i || i.busy) return;
    const { start, end } = i.draft;
    if (start === null || end === null) return setInsert({ ...i, error: "Mark the new step first: [ on its first frame, ] after its last" });
    const text = i.text.trim();
    setInsert({ ...i, busy: true, error: null });
    const sent = edit({ op: "add", level: i.ctx.level, text, start_frame: start, end_frame: end, trim: true }, addedLabel,
      { panel: true, play: true, focusText: !text });
    if (!sent) setInsert({ ...i, busy: false }); // refused while the server is down: no answer will clear it
  }, [addedLabel, edit]);

  const markPanel = useCallback((which: "start" | "end") => {
    const i = insertRef.current;
    if (!i || i.busy) return;
    const name = (id: string | null) => (id && segs.get(id) ? nameOf(segs.get(id)!) : undefined);
    const r = markDraft(i.ctx, i.draft, which, here(), { before: name(i.ctx.before), after: name(i.ctx.after),
      parent: name(i.ctx.parentId) ?? "the video" });
    setInsert("refuse" in r ? { ...i, error: r.refuse } : { ...i, draft: r.draft, error: null });
  }, [here, nameOf, segs]);

  /** Add above / below the selection (editor and row menu): the panel between it and its neighbour. */
  const addBeside = useCallback((side: "after" | "before") => {
    const d = docRef.current, s = shownSel;
    if (!d || !s || editsPaused) return;
    if (s.review.status === "rejected") return setBlocked("Restore it first");
    if (!PUSH_LEVELS.has(s.level)) return setBlocked("Steps can only be added inside subtasks and other segments");
    const { ctx, draft } = besidePanel(d, s, side);
    openPanel(ctx, draft);
  }, [editsPaused, openPanel, shownSel]);

  /** An episode with no subtasks: one subtask over the whole episode, the same as filling its gap. */
  const addFirstSubtask = useCallback((episode: Segment) => {
    if (!docRef.current || editsPaused) return;
    edit({ op: "add", level: "subtask", text: "", start_frame: episode.start_frame, end_frame: episode.end_frame },
      addedLabel, { focusText: true, play: true });
  }, [addedLabel, edit, editsPaused]);

  /** The gap menu (plan 2026-10-11 #3): fill the gap between the blocks around the pointer, or mark it idle. Where
   *  the clicked level has no parent there, it offers the missing episode or cycle instead (plan 2026-10-11, gap
   *  parents). */
  const openGapMenu = useCallback((point: TimelinePoint) => {
    const d = docRef.current, v = snapRef.current?.view;
    if (!d || !v) return;
    const { gaps, blocked } = gapOffers(d, new Set(v.covered), point.level, point.frame);
    if (!gaps.length && !blocked) return;
    setMenu(null);
    const anchor = new DOMRect(point.x, point.y, 0, 0);
    if (!gaps.length) return setGapMenu({ anchor, items: [{ label: blocked!, disabled: true, onSelect: () => {} }] });
    const items = (g: Gap): MenuItem[] => {
      const span = `f${formatFrame(g.start)}–f${formatFrame(g.end)}`;
      const word = g.level === "other" ? "other segment" : LEVEL_NAMES[g.level].toLowerCase();
      const range = { start_frame: g.start, end_frame: g.end };
      return [
        { label: `Add ${word} · ${span} (${((g.end - g.start) / d.video.fps).toFixed(2)} s)`, disabled: editsPaused,
          onSelect: () => edit({ op: "add", level: g.level, text: "", ...range }, addedLabel, { focusText: true, play: true }) },
        ...(PUSH_LEVELS.has(g.level) ? [{ label: "Mark it idle", disabled: editsPaused,
          onSelect: () => edit({ op: "add", level: g.level, text: "Idle", idle: true, status: "approved", ...range },
            `Marked ${span} idle`) }] : []),
      ];
    };
    setGapMenu({ anchor, items: gaps.flatMap(items) });
  }, [addedLabel, edit, editsPaused]);

  /** A right-click on a block in the lanes or the zoom strip: its row menu, selected without playing. */
  const openBlockMenu = useCallback((id: string, x: number, y: number) => {
    const s = docRef.current?.segments.find((x) => x.id === id);
    if (!s || !docRef.current || !hasRowMenu(docRef.current, s)) return;
    setGapMenu(null);
    select(id, false);
    setMenu({ id, anchor: new DOMRect(x, y, 0, 0), align: "start" });
  }, [select]);

  const mergeNext = useCallback((fromMouse: boolean) => {
    const d = docRef.current, s = sel;
    if (!d || !s) return;
    if (s.review.status === "rejected") return setBlocked("Restore it first");
    if (!PUSH_LEVELS.has(s.level)) return setBlocked("Only subtasks and other segments can be merged");
    const next = nextSibling(d, s);
    if (!next) {
      const parent = s.parent_id ? segs.get(s.parent_id) : undefined;
      return setBlocked(`${nameOf(s)} is the last in ${parent ? nameOf(parent) : "its stretch"}; nothing to merge with`);
    }
    const names = [nameOf(s), nameOf(next)];
    edit({ op: "merge", id: s.id, with_id: next.id }, (after: Snapshot, before: Snapshot) => {
      const old = new Set(before.doc.segments.map((x) => x.id));
      const merged = after.doc.segments.find((x) => !old.has(x.id));
      const into = merged ? ` into ${segmentName(after.view, merged)}` : "";
      return [`Merged ${names[0]} and ${names[1]}${into}`, ...editNotes(before, after, new Set([s.id, next.id]))].join(" · ");
    }, { focusText: fromMouse });
  }, [edit, nameOf, segs, sel]);

  /** Move an episode into the neighbouring cycle (plan 2026-10-12 B): one boundary edit on the cycle it joins, which
   *  the server pushes into the cycle it leaves. The toast says what moved, from the result. */
  const moveInto = useCallback((s: Segment, t: ReturnType<typeof moveTargets>[number]) => {
    const was = nameOf(s), into = nameOf(t.into), deleted = s.review.deleted;
    edit({ op: "set_bounds", id: t.into.id, start_frame: t.start, end_frame: t.end, push: true },
      (after: Snapshot, before: Snapshot) => {
        const now = after.view.labels[s.id];
        const head = deleted ? `Moved the deleted episode into ${into}`
          : `Moved ${was} into ${into}${now && now !== before.view.labels[s.id] ? ` (now ${now})` : ""}`;
        return [head, ...editNotes(before, after, new Set([t.into.id, s.id])), ...(deleted ? ["A restores it"] : [])].join(" · ");
      }, { focus: s.id });
  }, [edit, nameOf]);

  const remove = useCallback(() => {
    const s = sel;
    if (!s || s.review.deleted) return;
    const name = nameOf(s);
    edit({ op: "delete", id: s.id }, (after: Snapshot, before: Snapshot) => {
      // Deleting an episode deletes its subtasks too: say how many (plan 2026-10-12 #3).
      const was = new Set(before.doc.segments.filter((x) => x.review.deleted).map((x) => x.id));
      const steps = after.doc.segments.filter((x) => x.id !== s.id && x.review.deleted && !was.has(x.id)).length;
      const what = steps ? ` and its ${steps} subtask${steps === 1 ? "" : "s"}` : "";
      return [`Deleted ${name}${what}`, ...editNotes(before, after, new Set([s.id]))].join(" · ");
    });
  }, [edit, nameOf, sel]);

  /** Open the label mistake Change list for the selected subtask (DR10), under the editor's Change button. */
  const openMistakes = useCallback(() => {
    const s = sel;
    if (!s) return;
    if (s.level !== "subtask") return setBlocked("Only subtasks have a label mistake");
    const button = editor.current?.mistakeButton();
    if (!button) return;
    setMenu(null);
    setGapMenu(null);
    setMistakeMenu({ id: s.id, anchor: button.getBoundingClientRect(),
      back: document.activeElement instanceof HTMLElement ? document.activeElement : null });
  }, [sel]);

  const mistakeItems = (s: Segment): MenuItem[] => {
    const label = view?.labels[s.id] || nameOf(s);
    const choose = (error_type: ErrorType | null, name: string) => () =>
      edit({ op: "set_error_type", id: s.id, error_type }, `Label mistake on ${label}: ${name}`);
    const derived = derivedText(view?.mistakes[s.id] ?? []);
    return [
      { label: `From your edits · ${derived}`, disabled: editsPaused, onSelect: choose(null, `from your edits (${derived})`) },
      ...MISTAKE_CHOICES.map((k, i) => ({ label: MISTAKE_NAMES[k], divider: i === 0, disabled: editsPaused,
        onSelect: choose(k, MISTAKE_NAMES[k]) })),
    ];
  };

  const run = useCallback((action: Action) => {
    const d = docRef.current;
    if (action === "save") return void save();
    if (action === "help") return setShowKeys(true);
    if (action === "nextEpisode") return ready ? void openNext() : undefined;
    if (!d || !view || !ready) return;
    if (EDIT_ACTIONS.has(action) && editsPaused) return;
    const walk = view.walk[chip];
    const s = sel;
    switch (action) {
      case "play": return player.current?.toggle();
      case "loop": return setLoop((l) => !l);
      case "next": case "prev": {
        const id = step(walk, d, selectedRef.current, action === "next" ? 1 : -1);
        return id && select(id);
      }
      case "nextPending": {
        const id = nextPending(walk, d, selectedRef.current);
        return id ? select(id) : say(`Nothing pending among ${chip === "cycle" ? "cycles" : chip === "episode" ? "episodes" : "subtasks"}`);
      }
      case "approve": case "reject": case "markPending": {
        if (!s) return;
        const status = action === "approve" ? "approved" : action === "reject" ? "rejected" : "pending";
        if (s.review.status === status) return; // A, R and U on the current status send nothing (design DS-2)
        // A restored segment named with its number after the restore: a covered one has none before (design H2).
        // A restored episode comes back alone; its deleted subtasks say how to restore them, as pending (U), since A
        // would approve steps nobody has checked (plan 2026-10-12 #3).
        const label: Label = s.review.status === "rejected"
          ? (after: Snapshot) => {
            const restored = `Restored ${segmentName(after.view, after.doc.segments.find((x) => x.id === s.id) ?? s)} as ${status}`;
            const kept = after.doc.segments.filter((x) => x.parent_id === s.id && x.level === "subtask" && x.review.deleted).length;
            return kept ? `${restored} · its ${kept} subtask${kept === 1 ? " stays" : "s stay"} deleted (U restores each as pending)` : restored;
          }
          : status === "pending" ? `Marked ${nameOf(s)} pending`
          : `${status === "approved" ? "Approved" : "Rejected"} ${nameOf(s)}`;
        return edit({ op: "set_status", id: s.id, status }, label);
      }
      case "markIdle": {
        const f = here();
        const place = idlePlacement(d, f);
        if ("blocked" in place) return say(place.blocked);
        const range = addRange(d, place.level, place.parentId, f);
        if (!range) return say("No room for an idle segment at the playhead");
        return edit({ op: "add", level: place.level, text: "Idle", idle: true, status: "approved", ...range },
          `Marked idle at frame ${f.toLocaleString("en-US")}`, { atPlayhead: true });
      }
      case "markSpanIdle": {
        // A wrong prediction becomes idle as a new segment over its exact frames; the rejected one stays (ENG-7).
        if (!s) return;
        if (s.level !== "subtask" && s.level !== "other") return setBlocked("Idle can only mark a subtask or an other segment");
        if (s.review.status !== "rejected") return setBlocked("Reject it first; then Shift+I marks its span idle");
        return edit({ op: "add", level: s.level, text: "Idle", idle: true, status: "approved",
          start_frame: s.start_frame, end_frame: s.end_frame }, `Marked the span of ${nameOf(s)} idle`);
      }
      case "toggleFailed": {
        if (!s) return;
        const outcome = s.outcome === "failed" ? "success" : "failed";
        return edit({ op: "set_outcome", id: s.id, outcome },
          outcome === "failed" ? `Marked ${nameOf(s)} a failed attempt` : `Marked ${nameOf(s)} a success`);
      }
      case "editText": return editor.current?.focusText(true);
      case "mistake": return openMistakes();
      case "comment": return editor.current?.focusComment();
      case "setStart": case "setEnd": {
        // The bounds as last sent: a ] still on its way must not be undone by a [ right after it (eng review).
        const f0 = inflightRef.current;
        const b = s && f0?.id === s.id ? { start_frame: f0.start, end_frame: f0.end } : s;
        if (!s || !b) return;
        // [ starts at the frame on screen; ] ends after it (ends are exclusive).
        const f = here();
        const [start, end] = action === "setStart" ? [f, b.end_frame] : [b.start_frame, f + 1];
        if (end <= start) return setBlocked(action === "setStart" ? "The start must come before the end" : "The end must come after the start");
        return edit({ op: "set_bounds", id: s.id, start_frame: start, end_frame: end, push: true }, moveLabel(s));
      }
      case "stepBack": return player.current?.step(-1);
      case "stepForward": return player.current?.step(1);
      case "stepBack10": return player.current?.step(-10);
      case "stepForward10": return player.current?.step(10);
      case "child": { const id = s && firstChild(d, s.id, new Set(view.covered)); return id && select(id); }
      case "parent": return s?.parent_id && select(s.parent_id);
      case "chipCycle": return view.counts.cycle[1] > 0 && setChip("cycle");
      case "chipEpisode": return view.counts.episode[1] > 0 && setChip("episode");
      case "chipSubtask": return view.counts.subtask[1] > 0 && setChip("subtask");
      case "undo": return undoRedo("undo");
      case "redo": return undoRedo("redo");
      case "add": {
        const f = here();
        const plan = insertAction(d, new Set(view.covered), chip, shownSel, f, nameOf);
        if (plan.kind === "refuse") return say(plan.message);
        if (plan.kind === "panel") return openPanel(plan.ctx, plan.draft);
        return edit({ op: "add", level: plan.level, text: "", ...plan.range },
          `Added a ${LEVEL_NAMES[plan.level].toLowerCase()} at frame ${f.toLocaleString("en-US")}`, { atPlayhead: true });
      }
      case "merge": return mergeNext(false);
      case "delete": return remove();
      case "rowMenu": {
        if (!s) return;
        const row = document.querySelector<HTMLElement>(`.row[data-id="${CSS.escape(s.id)}"]:not(.closeout)`);
        // Only rows that offer a menu (subtasks, others, an episode with no subtasks) open one.
        return row?.querySelector(".rmenu") && setMenu({ id: s.id, anchor: row.getBoundingClientRect() });
      }
      case "split": {
        if (!s) return;
        const at = here();
        if (!(s.start_frame < at && at < s.end_frame)) return setBlocked("Move the playhead inside the segment to split it");
        return edit({ op: "split", id: s.id, at_frame: at }, `Split ${nameOf(s)}`);
      }
    }
  }, [chip, edit, editsPaused, here, mergeNext, moveLabel, nameOf, openMistakes, openNext, openPanel, ready, remove, save, say,
    sel, select, shownSel, undoRedo, view]);

  /** Keys while the New subtask panel is open: [ ] mark, Space plays the mark, Enter adds, Esc cancels, E describes. */
  const runPanel = useCallback((action: Action) => {
    switch (action) {
      case "play": return player.current?.toggle();
      case "loop": return setLoop((l) => !l);
      case "stepBack": return player.current?.step(-1);
      case "stepForward": return player.current?.step(1);
      case "stepBack10": return player.current?.step(-10);
      case "stepForward10": return player.current?.step(10);
      case "setStart": return markPanel("start");
      case "setEnd": return markPanel("end");
      case "child": return addFromPanel();
      case "parent": return closePanel();
      case "editText": return panelRef.current?.focusText();
      case "save": return void save();
      case "help": return setShowKeys(true);
      case "undo": case "redo": return say("Finish or cancel the new step first");
    }
  }, [addFromPanel, closePanel, markPanel, save, say]);

  // The keydown listener is attached once and calls the handler of the latest render, swapped in when React commits
  // it. Re-attaching the listener in an effect left a gap after each commit in which a key reached the previous
  // render's handler: a key pressed as a video appeared was lost, and one pressed right after J could act on the
  // segment J left (investigation 2026-10-11).
  const onKeyRef = useRef<(e: KeyboardEvent) => void>(() => {});
  // Whether the focused element got focus from the keyboard (Tab, or a focus move after keyboard use) rather than a
  // click: :focus-visible as it was when focus arrived. Read at keydown it cannot tell, because Chromium turns it on
  // for a clicked button as soon as any key goes down.
  const keyboardFocus = useRef(false);
  useLayoutEffect(() => {
    onKeyRef.current = (e: KeyboardEvent) => {
      if (overview || adding || conflict || leaving || showKeys || pickerOpen || menu || gapMenu || mistakeMenu || draftMenu) return; // dialogs and menus own the keyboard
      // Enter and Space on a button or link reached with the keyboard press it (the panel's Cancel cancels). After a
      // click on a button, Space still plays.
      if ((e.key === "Enter" || e.key === " ") && keyboardFocus.current
        && (e.target as Element | null)?.matches?.("button, a[href]")) return;
      // A mouse insert is on its way: letters typed for the step's name must not fire shortcuts (design H1).
      if (naming.current && e.key.length === 1 && !e.metaKey && !e.ctrlKey) return e.preventDefault();
      const action = actionFor({ key: e.key, metaKey: e.metaKey, ctrlKey: e.ctrlKey, shiftKey: e.shiftKey,
        altKey: e.altKey, target: e.target as HTMLElement | null });
      if (!action) return;
      // Inside the outline tree, Enter/Space act on rows like elsewhere; arrows up/down are the tree's own.
      e.preventDefault();
      if (insertRef.current) runPanel(action);
      else run(action);
    };
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => onKeyRef.current(e);
    const onFocus = (e: FocusEvent) => { keyboardFocus.current = (e.target as Element).matches?.(":focus-visible") ?? false; };
    window.addEventListener("keydown", onKey);
    window.addEventListener("focusin", onFocus);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("focusin", onFocus);
    };
  }, []);

  // Play the selection once the video element exists (first open selects before the player mounts).
  const onPlayhead = useCallback((f: number) => {
    playheadRef.current = f;
    setPlayhead(f);
  }, []);
  // Behind the Overview or New task it waits until the review is back on screen.
  const hidden = overview !== null || adding;
  const toPlay = useRef(false); // set when a video finishes loading
  useEffect(() => { toPlay.current = load.kind === "ready"; }, [load.kind, videoId]);
  useEffect(() => {
    if (!toPlay.current || hidden) return;
    toPlay.current = false;
    const s = docRef.current?.segments.find((x) => x.id === selectedRef.current);
    if (s) requestAnimationFrame(() => player.current?.playSegment(s));
  }, [load.kind, videoId, hidden]);

  /** The row menu's items for a segment (design H7e, O2): add above / below, merge, delete or restore. */
  const menuItems = (s: Segment): MenuItem[] => {
    const d = docRef.current, v = snapRef.current?.view;
    if (!d || !v) return [];
    const off = editsPaused;
    if (s.level === "episode") return [
      ...moveTargets(d, s).map((t) => ({ label: `Move into ${nameOf(t.into)}`, disabled: off, onSelect: () => moveInto(s, t) })),
      ...(emptyEpisode(d, s) ? [{ label: "Add subtask", disabled: off, onSelect: () => addFirstSubtask(s) }] : []),
    ];
    const rejected = s.review.status === "rejected";
    const next = rejected ? null : nextSibling(d, s);
    const parent = s.parent_id ? segs.get(s.parent_id) : undefined;
    const kind = s.level === "subtask" ? "subtask" : "other segment";
    const restore: MenuItem = { label: "Restore", key: "A", disabled: off, onSelect: () => run("approve") };
    const remove_: MenuItem = { label: "Delete", key: "⌘⌫", danger: true, divider: true, disabled: off, onSelect: remove };
    return [
      { label: `Add ${kind} above`, disabled: off || rejected, title: rejected ? "Restore it first" : undefined,
        onSelect: () => addBeside("before") },
      { label: `Add ${kind} below`, disabled: off || rejected, title: rejected ? "Restore it first" : undefined,
        onSelect: () => addBeside("after") },
      { label: next ? `Merge with next · ${v.labels[next.id] || nameOf(next)}` : "Merge with next", key: "M",
        disabled: off || !next,
        title: rejected ? "Restore it first" : next ? undefined : `Last in ${parent ? nameOf(parent) : "its stretch"}`,
        onSelect: () => mergeNext(true) },
      ...(rejected ? [restore] : []),
      ...(s.review.deleted ? [] : [remove_]),
    ];
  };

  // The menu belongs to one row: if the selection moves away by any route, it closes (and stops owning the keys).
  useEffect(() => {
    if (menu && selected !== menu.id) setMenu(null);
    if (mistakeMenu && selected !== mistakeMenu.id) setMistakeMenu(null);
  }, [menu, mistakeMenu, selected]);

  const banner = serverDown && (
    <div className="msg bad banner" role="alert">
      <Glyph name="rejected" />
      <span>Couldn't apply your last change: {serverDown}. Start it with <span className="mono">make review</span>, then Retry.</span>
      <button className="btn" onClick={() => { setServerDown(null); queue.retry(); }}>Retry</button>
    </div>
  );
  const toastEl = toast && (
    <div className="toast" key={toast.n}>
      {toast.text}
    </div>
  );

  return (<>
    <div className={`app${insert ? " inserting" : ""}`} ref={appRef} inert={hidden}>
      <Header user={user} demo={demo} videos={videos} videosError={videosError} current={current} view={view} unsaved={unsaved} saveState={saveState}
        pickerOpen={pickerOpen} onPicker={setPickerOpen} onOpen={openVideo} onSave={() => void save()}
        onNextError={nextError} onSignOut={() => void leave(onSignOut)} locked={locked} hasNext={following !== null}
        onNext={() => void openNext()} runLine={update && (running || unseen) ? runText(update) : null}
        onRunLine={openRun} onNew={demo === null ? openNew : null}
        onOverview={current?.task_key ? () => openOverview(current.task_key!) : null} />
      {ready && doc && view ? (
        <>
          <Outline doc={doc} view={view} selected={selected} chip={chip} onChip={setChip} onSelect={(id) => select(id)}
            onAdd={() => run("add")} onIdle={() => run("markIdle")} onReload={() => videoId && void doOpen(videoId)}
            menuFor={menu?.id ?? null} onMenu={(id, anchor) => { select(id, false); setMenu({ id, anchor }); }}
            skipped={skipped} onSeek={(f) => player.current?.seek(f)} locked={locked}
            source={<DraftSource doc={doc} drafts={drafts} onChange={setDraftMenu} />} />
          <Stage ref={player} src={api.videoUrl(doc.video.video_id)} startFrame={startFrame} doc={doc} view={view} selected={shownSel} loop={loop}
            playhead={playhead} onPlayhead={onPlayhead} onSelect={(id) => select(id)} onFollow={(id) => select(id, false)}
            banner={banner} toast={toastEl}
            pending={inflight && { id: inflight.id, start: inflight.start, end: inflight.end }}
            onBlockMenu={openBlockMenu} onGap={openGapMenu}
            onBounds={(id, start, end) => {
              const s = segs.get(id);
              if (s && !editsPaused) edit({ op: "set_bounds", id, start_frame: start, end_frame: end, push: true }, moveLabel(s));
            }}
            panel={insert && (
              <InsertPanel ref={panelRef} doc={doc} view={view} ctx={insert.ctx} draft={insert.draft} text={insert.text}
                error={insert.error} busy={insert.busy} title={insert.title} playhead={playhead}
                onDraft={(draft) => setInsert((i) => i && { ...i, draft, error: null })}
                onText={(text) => setInsert((i) => i && { ...i, text })}
                onAdd={addFromPanel} onCancel={closePanel}
                onSeek={(f) => player.current?.seek(f)} onScrub={(f) => player.current?.scrub(f)}
                names={insert.ctx.level === "subtask" ? names : null} />
            )} />
          <Editor ref={editor} doc={doc} view={view} seg={shownSel} disabled={editsPaused} blocked={blocked}
            onStatus={(status) => run(status === "approved" ? "approve" : status === "rejected" ? "reject" : "markPending")}
            onSpanIdle={() => run("markSpanIdle")}
            onAdd={addBeside} onMerge={() => mergeNext(true)} onDelete={remove}
            onToggleFailed={() => run("toggleFailed")} onMistake={openMistakes} names={names} locked={locked}
            onText={(text) => sel && edit({ op: "set_text", id: sel.id, text }, `Edited the text of ${nameOf(sel)}`)}
            onComment={(text) => sel && edit({ op: "comment", id: sel.id, text }, `Commented on ${nameOf(sel)}`)}
            onSetStart={() => run("setStart")} onSetEnd={() => run("setEnd")} />
        </>
      ) : (
        <>
          <nav className="outline" aria-label="Outline" />
          <main className="stage">
            <div className="video">
              <div className={`stage-msg${load.kind === "error" ? " error" : ""}`} role={load.kind === "error" ? "alert" : undefined}>
                {load.kind === "none" && (demo !== null ? "Pick an episode to review" : <>Pick an episode, or add your own data.
                  <button className="btn" onClick={openNew}>New task</button></>)}
                {load.kind === "loading" && "Loading video…"}
                {load.kind === "error" && <><Glyph name="error" />{load.message}
                  <button className="btn" onClick={() => videoId && void doOpen(videoId)}>Reload</button></>}
              </div>
            </div>
          </main>
          <aside className="editor" aria-label="Selected segment" />
        </>
      )}
      <div className="sr-only" aria-live="polite">{toast?.text}</div>
      {leaving && (
        <LeavePrompt unsaved={unsaved + (queue.stopped ? 1 : 0)}
          onSave={async () => { if (await save()) leaving.go(); setLeaving(null); }}
          onDiscard={() => { setLeaving(null); leaving.go(); }} onCancel={() => setLeaving(null)} />
      )}
      {conflict && (
        <ConflictDialog conflict={conflict} unsaved={unsaved} onOverwrite={() => void save(true)}
          onReload={() => videoId && void doOpen(videoId)} onCancel={() => setConflict(null)} />
      )}
      {showKeys && <KeyListDialog onClose={() => setShowKeys(false)} />}
      {draftMenu && doc && (
        <RowMenu anchor={draftMenu} align="start" label="Draft to start from" onClose={() => setDraftMenu(null)}
          items={drafts.map((d) => ({ label: draftName(d), disabled: d.file === doc.prediction_set?.file,
            title: d.file === doc.prediction_set?.file ? "Open now" : undefined,
            onSelect: () => void leave(() => void doOpen(doc.video.video_id, d.file)) }))} />
      )}
      {gapMenu && (
        <RowMenu anchor={gapMenu.anchor} align="start" label="Empty timeline" items={gapMenu.items} onClose={() => setGapMenu(null)} />
      )}
      {mistakeMenu && sel && sel.id === mistakeMenu.id && (
        <RowMenu anchor={mistakeMenu.anchor} align="start" label={`Label mistake of ${nameOf(sel)}`} items={mistakeItems(sel)}
          onClose={() => { setMistakeMenu(null); mistakeMenu.back?.focus(); }} />
      )}
      {menu && sel && sel.id === menu.id && (
        <RowMenu anchor={menu.anchor} align={menu.align} label={`Actions for ${nameOf(sel)}`} items={menuItems(sel)}
          onClose={() => {
            setMenu(null);
            document.querySelector<HTMLElement>(`.row[data-id="${CSS.escape(menu.id)}"]:not(.closeout)`)?.focus();
          }} />
      )}
    </div>
    {overview && (
      <Overview key={overview} demo={demo !== null} taskKey={overview} run={update} onRun={setUpdate} onClose={closeOverview}
        hasNext={ready && (drafted === videoId || following !== null)} onDrafts={() => void refreshVideos()}
        onNext={() => {
          setOverview(null);
          if (drafted === videoId) return setDrafted(null); // the open one waits for its review
          void openNext();
        }} />
    )}
    {adding && <NewTask form={newForm} onForm={setNewForm} run={update} onRun={setUpdate} onClose={closeNew} onLand={land} />}
  </>);
}

function draftName(d: DraftVersion): string {
  return d.label === "Dataset labels" ? `Dataset labels, written by ${d.by === "people" ? "people" : "a machine"}` : d.label;
}

/** The line at the top of the outline that says which labels the review starts, or started, from. */
function DraftSource({ doc, drafts, onChange }: {
  doc: ReviewFile; drafts: DraftVersion[]; onChange: (anchor: DOMRect) => void;
}) {
  if (!doc.prediction_set) return null;
  const used = drafts.find((d) => d.file === doc.prediction_set!.file);
  const saved = doc.revision > 0;
  return (
    <div className="draft-source meta">
      {used?.by === "machine" && <Glyph name="model" title="Labelled by a machine" />}
      <span>{saved ? "Started from" : "Draft"}: {used ? draftName(used) : doc.prediction_set.model}</span>
      {!saved && drafts.length > 1 && <>
        <span className="sep">·</span>
        <button type="button" className="linkbtn" aria-haspopup="menu"
          onClick={(e) => onChange(e.currentTarget.getBoundingClientRect())}>Change</button>
      </>}
    </div>
  );
}
