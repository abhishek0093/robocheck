import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api } from "./api";
import { editNotes, nextSibling, PUSH_LEVELS, segmentName } from "./blocks";
import { ConflictDialog, KeyListDialog, LeavePrompt } from "./Dialogs";
import { EditQueue } from "./editQueue";
import { Editor, type EditorHandle } from "./Editor";
import { Glyph } from "./Glyph";
import { Header, type SaveState } from "./Header";
import { History } from "./history";
import { actionFor, EDIT_ACTIONS, type Action } from "./keys";
import { addRange, byId, firstChild, idlePlacement, insertAction, insertPoint, nextPending, step } from "./nav";
import { Outline } from "./Outline";
import { RowMenu, type MenuItem } from "./RowMenu";
import { Stage, type PlayerHandle } from "./Stage";
import { LEVEL_NAMES, type Edit, type ReviewFile, type Segment, type Snapshot, type VideoItem, type WalkLevel } from "./types";

type Load = { kind: "none" } | { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready" };
/** A toast label, or one written after the edit so it can use the new numbers (design H2). */
type Label = string | ((after: Snapshot, before: Snapshot) => string);
interface EditOptions {
  atPlayhead?: boolean; // refusals go to the toast (DX-10)
  focusText?: boolean; // a mouse insert or merge: name the step next (design H1)
}
type Conflict = { revision: number; saved_by: string | null; saved_at: string | null };


export function Review({ user, onSignOut }: { user: string; onSignOut: () => void }) {
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [pickerOpen, setPickerOpen] = useState(true);
  const [videoId, setVideoId] = useState<string | null>(null);
  const [load, setLoad] = useState<Load>({ kind: "none" });
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [chip, setChip] = useState<WalkLevel>("subtask");
  const [unsaved, setUnsaved] = useState(0);
  const [saveState, setSaveState] = useState<SaveState>({ kind: "idle" });
  const [conflict, setConflict] = useState<Conflict | null>(null);
  const [leaveTarget, setLeaveTarget] = useState<string | null>(null);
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
  const [menu, setMenu] = useState<{ id: string; anchor: DOMRect } | null>(null);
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

  const refreshVideos = useCallback(() => api.videos().then(setVideos).catch(() => {}), []);
  useEffect(() => { void refreshVideos(); }, [refreshVideos]);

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
      if (!changed) { naming.current = false; return; } // a no-op (say a second A): no undo step, no toast (ENG-10)
      const before = snapRef.current;
      const raw = labels.current.get(edit) ?? "Change";
      const label = typeof raw === "function" ? (before ? raw(s, before) : "Change") : raw;
      const old = new Set(before?.doc.segments.map((x) => x.id) ?? []);
      const added = s.doc.segments.find((x) => !old.has(x.id));
      history.current?.push(s, label, "id" in edit ? edit.id : added?.id ?? null);
      show(s);
      setBlocked(null);
      say(`${label} · ⌘Z to undo`);
      if (added && edit.op === "add") setSelected(added.id);
      if (added && (edit.op === "insert" || edit.op === "merge")) select(added.id);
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
      if (options.current.get(edit)?.atPlayhead) say(message);
      else setBlocked(message);
    },
    failed: (message) => {
      naming.current = false;
      setServerDown(message === "Server not responding" ? "server not responding" : message);
    },
    signedOut: () => {},
  }), [show, say, select]);

  const doOpen = useCallback(async (id: string) => {
    queue.clear();
    setServerDown(null);
    setBlocked(null);
    setConflict(null);
    setLeaveTarget(null);
    setPickerOpen(false);
    setVideoId(id);
    setLoad({ kind: "loading" });
    setSnap(null);
    try {
      const s = await api.open(id);
      history.current = new History(s);
      baseRevision.current = s.doc.revision;
      setSaveState({ kind: "idle" });
      show(s);
      setLoad({ kind: "ready" });
      setChip(s.view.counts.subtask[1] > 0 ? "subtask" : s.view.counts.episode[1] > 0 ? "episode" : "cycle");
      setSelected(s.view.first_pending ?? s.view.walk.subtask[0] ?? s.doc.segments[0]?.id ?? null);
    } catch (err) {
      history.current = null;
      docRef.current = null;
      setLoad({ kind: "error", message: (err as Error).message });
    }
  }, [queue, show]);

  const openVideo = useCallback((id: string) => {
    if (id === videoId && load.kind === "ready") return setPickerOpen(false);
    if ((history.current?.unsaved ?? 0) > 0) {
      setPickerOpen(false);
      return setLeaveTarget(id);
    }
    void doOpen(id);
  }, [videoId, load.kind, doOpen]);

  // Closing the tab with unsaved changes asks the browser's leave prompt (design D4).
  useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if ((history.current?.unsaved ?? 0) > 0) e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, []);

  // ---------------------------------------------------------------- edits, undo, save

  const ready = load.kind === "ready" && doc !== null;
  const editsPaused = serverDown !== null;

  const edit = useCallback((e: Edit, label: Label, opts: EditOptions = {}) => {
    if (!docRef.current) return;
    labels.current.set(e, label);
    options.current.set(e, opts);
    if (!queue.push(e)) return setServerDown((m) => m ?? "server not responding");
    if (opts.focusText) naming.current = true; // only once queued: a refused push must not leave keys ignored
  }, [queue]);

  const nameOf = useCallback((s: Segment) => (snap ? segmentName(snap.view, s) : LEVEL_NAMES[s.level]), [snap]);

  const undoRedo = useCallback((which: "undo" | "redo") => {
    const h = history.current;
    if (!h) return;
    if (queue.busy || queue.stopped) return say("Wait for the last change to reach the server");
    const entry = which === "undo" ? h.undo() : h.redo();
    if (!entry) return say(which === "undo" ? "Nothing to undo" : "Nothing to redo");
    show(h.current);
    say(`${which === "undo" ? "Undid" : "Redid"}: ${entry.label}`);
    // Back to the segment the change acted on, when it exists in the restored document (design M1).
    if (entry.focus && h.current.doc.segments.some((x) => x.id === entry.focus)) select(entry.focus, false);
  }, [queue, say, select, show]);

  const waitForQueue = useCallback(async () => {
    while (queue.busy && !queue.stopped) await new Promise((r) => setTimeout(r, 20));
  }, [queue]);

  const save = useCallback(async (overwrite = false): Promise<boolean> => {
    if (!docRef.current || !history.current) return false;
    setConflict(null);
    setSaveState({ kind: "saving" });
    await waitForQueue();
    try {
      const s = await api.save(docRef.current, baseRevision.current, overwrite);
      baseRevision.current = s.doc.revision;
      history.current.markSaved(s);
      show(s);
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
    }
  }, [waitForQueue, show, refreshVideos]);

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
  const insertLabel = useCallback((after: Snapshot, before: Snapshot) => {
    const old = new Set(before.doc.segments.map((x) => x.id));
    const added = after.doc.segments.find((x) => !old.has(x.id));
    if (!added) return "Inserted a step";
    return [`Inserted ${segmentName(after.view, added)}`, ...editNotes(before, after, new Set([added.id]))].join(" · ");
  }, []);

  const moveLabel = useCallback((s: Segment) => (after: Snapshot, before: Snapshot) =>
    [`Moved ${segmentName(after.view, s)}`, ...editNotes(before, after, new Set([s.id]))].join(" · "), []);

  /** Add above / below the selection (editor and row menu): the new step takes the selection's first or last 2 s. */
  const addBeside = useCallback((side: "after" | "before") => {
    const d = docRef.current, s = sel;
    if (!d || !s || editsPaused) return;
    if (s.review.status === "rejected") return setBlocked("Restore it first");
    if (!PUSH_LEVELS.has(s.level)) return setBlocked("Steps can only be added inside subtasks and other segments");
    const at = insertPoint(s, side, d.video.fps);
    if (at === null) return setBlocked(`${nameOf(s)} is too short to share`);
    edit({ op: "insert", id: s.id, at_frame: at, side }, insertLabel, { focusText: true });
  }, [edit, editsPaused, insertLabel, nameOf, sel]);

  /** An episode with no subtasks gets its first one on its first 2 s. */
  const addFirstSubtask = useCallback((episode: Segment) => {
    const d = docRef.current;
    if (!d || editsPaused) return;
    const end = Math.min(episode.end_frame, episode.start_frame + Math.round(2 * d.video.fps));
    edit({ op: "add", level: "subtask", text: "", start_frame: episode.start_frame, end_frame: end },
      `Added a subtask to ${nameOf(episode)}`, { focusText: true });
  }, [edit, editsPaused, nameOf]);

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

  const remove = useCallback(() => {
    const s = sel;
    if (!s || s.review.deleted) return;
    const name = nameOf(s);
    edit({ op: "delete", id: s.id }, (after: Snapshot, before: Snapshot) => {
      // Deleting an episode leaves its subtasks without one: say how many (design M1).
      const orphaned = s.level === "episode"
        ? after.doc.segments.filter((x) => x.level === "subtask" && x.parent_id === null
          && before.doc.segments.find((b) => b.id === x.id)?.parent_id === s.id).length : 0;
      const what = orphaned ? [`${orphaned} subtask${orphaned === 1 ? " is" : "s are"} now outside every episode`] : [];
      return [`Deleted ${name}`, ...what, ...editNotes(before, after, new Set([s.id]))].join(" · ");
    });
  }, [edit, nameOf, sel]);

  const run = useCallback((action: Action) => {
    const d = docRef.current;
    if (action === "save") return void save();
    if (action === "help") return setShowKeys(true);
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
        const label: Label = s.review.status === "rejected"
          ? (after: Snapshot) => `Restored ${segmentName(after.view, after.doc.segments.find((x) => x.id === s.id) ?? s)} as ${status}`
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
      case "editText": return editor.current?.focusText();
      case "comment": return editor.current?.focusComment();
      case "setStart": case "setEnd": {
        if (!s) return;
        // [ starts at the frame on screen; ] ends after it (ends are exclusive).
        const f = here();
        const [start, end] = action === "setStart" ? [f, s.end_frame] : [s.start_frame, f + 1];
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
        const plan = insertAction(d, chip, s, f, nameOf);
        if (plan.kind === "refuse") return say(plan.message);
        if (plan.kind === "insert")
          return edit({ op: "insert", id: plan.id, at_frame: plan.at, side: "after" }, insertLabel, { atPlayhead: true });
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
  }, [chip, edit, editsPaused, here, insertLabel, mergeNext, moveLabel, nameOf, ready, remove, save, say, sel, select,
    undoRedo, view]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (conflict || leaveTarget || showKeys || pickerOpen || menu) return; // dialogs and the row menu own the keyboard
      // A mouse insert is on its way: letters typed for the step's name must not fire shortcuts (design H1).
      if (naming.current && e.key.length === 1 && !e.metaKey && !e.ctrlKey) return e.preventDefault();
      const action = actionFor({ key: e.key, metaKey: e.metaKey, ctrlKey: e.ctrlKey, shiftKey: e.shiftKey,
        altKey: e.altKey, target: e.target as HTMLElement | null });
      if (!action) return;
      // Inside the outline tree, Enter/Space act on rows like elsewhere; arrows up/down are the tree's own.
      e.preventDefault();
      run(action);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [conflict, leaveTarget, showKeys, pickerOpen, menu, run]);

  // Play the selection once the video element exists (first open selects before the player mounts).
  const onPlayhead = useCallback((f: number) => {
    playheadRef.current = f;
    setPlayhead(f);
  }, []);
  useEffect(() => {
    if (load.kind === "ready" && selectedRef.current) {
      const s = docRef.current?.segments.find((x) => x.id === selectedRef.current);
      if (s) requestAnimationFrame(() => player.current?.playSegment(s));
    }
    // Only when a video finishes loading.
  }, [load.kind, videoId]);

  /** The row menu's items for a segment (design H7e, O2): add above / below, merge, delete or restore. */
  const menuItems = (s: Segment): MenuItem[] => {
    const d = docRef.current, v = snapRef.current?.view;
    if (!d || !v) return [];
    const off = editsPaused;
    if (s.level === "episode") return [{ label: "Add subtask", disabled: off, onSelect: () => addFirstSubtask(s) }];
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
  }, [menu, selected]);

  const current = videos.find((v) => v.video_id === videoId) ?? null;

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

  return (
    <div className="app">
      <Header user={user} videos={videos} current={current} view={view} unsaved={unsaved} saveState={saveState}
        pickerOpen={pickerOpen} onPicker={setPickerOpen} onOpen={openVideo} onSave={() => void save()}
        onNextError={nextError} onSignOut={onSignOut} />
      {ready && doc && view ? (
        <>
          <Outline doc={doc} view={view} selected={selected} chip={chip} onChip={setChip} onSelect={(id) => select(id)}
            onAdd={() => run("add")} onIdle={() => run("markIdle")} onReload={() => videoId && void doOpen(videoId)}
            menuFor={menu?.id ?? null} onMenu={(id, anchor) => { select(id, false); setMenu({ id, anchor }); }} />
          <Stage ref={player} src={api.videoUrl(doc.video.video_id)} doc={doc} view={view} selected={sel} loop={loop}
            playhead={playhead} onPlayhead={onPlayhead} onSelect={(id) => select(id)} banner={banner} toast={toastEl}
            onBounds={(id, start, end) => {
              const s = segs.get(id);
              if (s && !editsPaused) edit({ op: "set_bounds", id, start_frame: start, end_frame: end, push: true }, moveLabel(s));
            }} />
          <Editor ref={editor} doc={doc} view={view} seg={sel} disabled={editsPaused} blocked={blocked}
            onStatus={(status) => run(status === "approved" ? "approve" : status === "rejected" ? "reject" : "markPending")}
            onSpanIdle={() => run("markSpanIdle")}
            onAdd={addBeside} onMerge={() => mergeNext(true)} onDelete={remove}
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
                {load.kind === "none" && "Pick a video to review"}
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
      {leaveTarget && (
        <LeavePrompt unsaved={unsaved}
          onSave={async () => { const target = leaveTarget; if (await save()) void doOpen(target); else setLeaveTarget(null); }}
          onDiscard={() => void doOpen(leaveTarget)} onCancel={() => setLeaveTarget(null)} />
      )}
      {conflict && (
        <ConflictDialog conflict={conflict} unsaved={unsaved} onOverwrite={() => void save(true)}
          onReload={() => videoId && void doOpen(videoId)} onCancel={() => setConflict(null)} />
      )}
      {showKeys && <KeyListDialog onClose={() => setShowKeys(false)} />}
      {menu && sel && sel.id === menu.id && (
        <RowMenu anchor={menu.anchor} label={`Actions for ${nameOf(sel)}`} items={menuItems(sel)}
          onClose={() => {
            setMenu(null);
            document.querySelector<HTMLElement>(`.row[data-id="${CSS.escape(menu.id)}"]:not(.closeout)`)?.focus();
          }} />
      )}
    </div>
  );
}

