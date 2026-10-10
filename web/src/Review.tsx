import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api } from "./api";
import { ConflictDialog, KeyListDialog, LeavePrompt } from "./Dialogs";
import { EditQueue } from "./editQueue";
import { Editor, type EditorHandle } from "./Editor";
import { Glyph } from "./Glyph";
import { Header, type SaveState } from "./Header";
import { History } from "./history";
import { actionFor, type Action } from "./keys";
import { addRange, byId, firstChild, nextPending, step } from "./nav";
import { Outline } from "./Outline";
import { Stage, type PlayerHandle } from "./Stage";
import { LEVEL_NAMES, type Edit, type ReviewFile, type Segment, type Snapshot, type VideoItem, type WalkLevel } from "./types";

type Load = { kind: "none" } | { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready" };
type Conflict = { revision: number; saved_by: string | null; saved_at: string | null };

const EDIT_ACTIONS = new Set<Action>(["approve", "reject", "setStart", "setEnd", "add", "split"]);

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
  const labels = useRef(new WeakMap<Edit, string>());
  const player = useRef<PlayerHandle>(null);
  const editor = useRef<EditorHandle>(null);
  const playheadRef = useRef(0);
  const selectedRef = useRef<string | null>(null);
  selectedRef.current = selected;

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

  const refreshVideos = useCallback(() => api.videos().then(setVideos).catch(() => {}), []);
  useEffect(() => { void refreshVideos(); }, [refreshVideos]);

  const show = useCallback((s: Snapshot) => {
    docRef.current = s.doc;
    setSnap(s);
    setUnsaved(history.current?.unsaved ?? 0);
  }, []);

  const queue = useMemo(() => new EditQueue({
    apply: api.apply,
    current: () => docRef.current!,
    applied: (s, edit) => {
      const before = docRef.current;
      history.current?.push(s, labels.current.get(edit) ?? "Change");
      show(s);
      setBlocked(null);
      say(`${labels.current.get(edit) ?? "Changed"} · ⌘Z to undo`);
      if (edit.op === "add" && before) {
        const old = new Set(before.segments.map((x) => x.id));
        const added = s.doc.segments.find((x) => !old.has(x.id));
        if (added) setSelected(added.id);
      }
    },
    blocked: (message) => setBlocked(message),
    failed: (message) => setServerDown(message === "Server not responding" ? "server not responding" : message),
    signedOut: () => {},
  }), [show, say]);

  // ---------------------------------------------------------------- opening and leaving videos

  const select = useCallback((id: string | null, play = true) => {
    setSelected(id);
    setBlocked(null);
    const s = id && docRef.current ? docRef.current.segments.find((x) => x.id === id) : null;
    if (s && play) player.current?.playSegment(s);
  }, []);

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

  const edit = useCallback((e: Edit, label: string) => {
    if (!docRef.current) return;
    labels.current.set(e, label);
    if (!queue.push(e)) setServerDown((m) => m ?? "server not responding");
  }, [queue]);

  const nameOf = useCallback((s: Segment) => (s.level === "other" ? "Other" : `${LEVEL_NAMES[s.level]} ${snap?.view.labels[s.id] ?? ""}`), [snap]);

  const undoRedo = useCallback((which: "undo" | "redo") => {
    const h = history.current;
    if (!h) return;
    if (queue.busy || queue.stopped) return say("Wait for the last change to reach the server");
    const label = which === "undo" ? h.undo() : h.redo();
    if (!label) return say(which === "undo" ? "Nothing to undo" : "Nothing to redo");
    show(h.current);
    say(`${which === "undo" ? "Undid" : "Redid"}: ${label}`);
  }, [queue, say, show]);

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
      case "approve": case "reject": {
        if (!s) return;
        const status = action === "approve" ? "approved" : "rejected";
        if (s.review.status === status) return;
        return edit({ op: "set_status", id: s.id, status }, `${status === "approved" ? "Approved" : "Rejected"} ${nameOf(s)}`);
      }
      case "editText": return editor.current?.focusText();
      case "comment": return editor.current?.focusComment();
      case "setStart": case "setEnd": {
        if (!s) return;
        // [ starts at the frame on screen; ] ends after it (ends are exclusive).
        const f = playheadRef.current;
        const [start, end] = action === "setStart" ? [f, s.end_frame] : [s.start_frame, f + 1];
        if (end <= start) return setBlocked(action === "setStart" ? "The start must come before the end" : "The end must come after the start");
        return edit({ op: "set_bounds", id: s.id, start_frame: start, end_frame: end }, `Moved ${nameOf(s)}`);
      }
      case "stepBack": return player.current?.step(-1);
      case "stepForward": return player.current?.step(1);
      case "stepBack10": return player.current?.step(-10);
      case "stepForward10": return player.current?.step(10);
      case "child": { const id = s && firstChild(d, s.id); return id && select(id); }
      case "parent": return s?.parent_id && select(s.parent_id);
      case "chipCycle": return view.counts.cycle[1] > 0 && setChip("cycle");
      case "chipEpisode": return view.counts.episode[1] > 0 && setChip("episode");
      case "chipSubtask": return view.counts.subtask[1] > 0 && setChip("subtask");
      case "undo": return undoRedo("undo");
      case "redo": return undoRedo("redo");
      case "add": {
        const level = s?.level ?? (chip === "cycle" ? "cycle" : chip);
        const parentLevel = level === "subtask" ? "episode" : level === "episode" ? "cycle" : null;
        const f = playheadRef.current;
        const parent = parentLevel ? d.segments.find((x) => x.level === parentLevel && x.review.status !== "rejected"
          && x.start_frame <= f && f < x.end_frame) : undefined;
        const range = addRange(d, level, parent?.id ?? null, f);
        if (!range) return setBlocked("No room for a new segment at the playhead");
        return edit({ op: "add", level, text: "", ...range }, `Added a ${LEVEL_NAMES[level].toLowerCase()} at frame ${f.toLocaleString("en-US")}`);
      }
      case "split": {
        if (!s) return;
        const at = playheadRef.current;
        if (!(s.start_frame < at && at < s.end_frame)) return setBlocked("Move the playhead inside the segment to split it");
        return edit({ op: "split", id: s.id, at_frame: at }, `Split ${nameOf(s)}`);
      }
    }
  }, [chip, edit, editsPaused, nameOf, ready, save, say, sel, select, undoRedo, view]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (conflict || leaveTarget || showKeys || pickerOpen) return; // dialogs own the keyboard
      const action = actionFor({ key: e.key, metaKey: e.metaKey, ctrlKey: e.ctrlKey, shiftKey: e.shiftKey,
        altKey: e.altKey, target: e.target as HTMLElement | null });
      if (!action) return;
      // Inside the outline tree, Enter/Space act on rows like elsewhere; arrows up/down are the tree's own.
      e.preventDefault();
      run(action);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [conflict, leaveTarget, showKeys, pickerOpen, run]);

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
            onAdd={() => run("add")} onReload={() => videoId && void doOpen(videoId)} />
          <Stage ref={player} src={api.videoUrl(doc.video.video_id)} doc={doc} view={view} selected={sel} loop={loop}
            playhead={playhead} onPlayhead={onPlayhead} onSelect={(id) => select(id)} banner={banner} toast={toastEl}
            onBounds={(id, start, end) => {
              const s = segs.get(id);
              if (s && !editsPaused) edit({ op: "set_bounds", id, start_frame: start, end_frame: end }, `Moved ${nameOf(s)}`);
            }} />
          <Editor ref={editor} doc={doc} view={view} seg={sel} disabled={editsPaused} blocked={blocked}
            onStatus={(status) => run(status === "approved" ? "approve" : "reject")}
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
    </div>
  );
}

