import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "./api";
import { Glyph } from "./Glyph";
import { addText, foundText, megabytes } from "./newTaskText";
import type { Found, LabelsBy, RunState } from "./types";

/** What was chosen and typed; kept while the app is open, so going back to the review loses nothing. */
export interface NewTaskForm {
  how: "check" | "scratch" | null;
  source: string;
  found: Found | null;
  task: string; name: string; // of a folder of videos
  by: LabelsBy | null; // who wrote the dataset's labels, once chosen
}
export const EMPTY_FORM: NewTaskForm = { how: null, source: "", found: null, task: "", name: "", by: null };

/** The page for adding data: check labels a dataset has, or label videos from scratch. It covers the review, as the
 *  Overview does. Nothing is added before the last button. */
export function NewTask({ form, onForm, run, onRun, onClose, onLand }: {
  form: NewTaskForm; onForm: (form: NewTaskForm) => void;
  run: RunState | null; onRun: (run: RunState | null) => void;
  onClose: () => void; onLand: (run: RunState) => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [inside, setInside] = useState(""), [find, setFind] = useState("");
  const title = useRef<HTMLHeadingElement>(null);
  const mine = run?.kind === "add" ? run : null;
  const running = run?.status === "running", adding = running && mine !== null;
  const { how, source, found } = form;

  useEffect(() => { title.current?.focus(); }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // It ended while this page was open: go on to the next step, unless there is something to read first.
  const wasAdding = useRef(false);
  useEffect(() => {
    if (wasAdding.current && mine?.status === "done" && !mine.refused?.length) onLand(mine);
    wasAdding.current = adding;
  }, [adding, mine, onLand]);

  const act = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  };
  const look = (more: { source?: string; camera?: string; task?: string; count?: number; find?: string } = {}) => act(async () => {
    const seen = await api.look({ source, ...more });
    onForm({ ...form, source: more.source ?? source, found: seen, name: seen.kind === "videos" ? seen.name : form.name });
  });
  const check = (e: FormEvent) => { e.preventDefault(); void look(); };
  const add = (e: FormEvent) => {
    e.preventDefault();
    if (!found || !how || found.kind === "collection") return;
    void act(async () => onRun(await api.addData(found.kind === "videos"
      ? { how, source, name: form.name, task: form.task }
      : { how, source, name: found.name, task: found.task, camera: found.camera, count: found.count, labels_by: how === "check" ? by : undefined })));
  };
  const dataset = found?.kind === "dataset" ? found : null;
  const by = form.by ?? dataset?.labels_by ?? "machine";
  const labelled = dataset?.labelled ?? false;
  const wrongWay = found !== null && how === "check" && !labelled;
  const noRoom = dataset !== null && dataset.free_mb !== null && dataset.need_mb >= dataset.free_mb;
  const nothing = dataset !== null && dataset.left === 0;
  const locked = busy || adding;

  return (
    <main className="overview" aria-labelledby="new-title">
      <header className="bar">
        <span className="wordmark">robocheck</span>
        <span className="spacer" />
        <button className="btn" onClick={onClose}>Back to review <kbd>Esc</kbd></button>
      </header>
      <div className="ov-page">
        <h1 id="new-title" ref={title} tabIndex={-1}>New task</h1>
        <fieldset className="ov-choice" disabled={locked}>
          <legend>What do you want to do?</legend>
          {([["check", "Check labels I already have", "Your LeRobot dataset has step labels. Go through them and fix what is wrong."],
            ["scratch", "Label from scratch", "Your videos or dataset have no step labels. Claude writes a first draft from your guide, and you check it."],
          ] as const).map(([value, name, what]) => (
            <label key={value}>
              <input type="radio" name="how" checked={how === value} onChange={() => { setError(null); onForm({ ...form, how: value }); }} />
              <span><b>{name}</b><span className="meta">{what}</span></span>
            </label>))}
        </fieldset>

        {how && <form onSubmit={check}>
          <label htmlFor="new-source">Folder on this computer, or a Hugging Face dataset name</label>
          <div className="ov-actions ov-field">
            <input id="new-source" type="text" autoComplete="off" spellCheck={false} value={source} disabled={locked}
              aria-describedby="new-source-note new-error" onChange={(e) => { setError(null); onForm({ ...form, source: e.target.value, found: null }); }} />
            <button className={`btn${found ? "" : " primary"}`} type="submit" disabled={locked}>{busy && !found ? "Checking" : "Check"}</button>
          </div>
          <p className="meta" id="new-source-note">{how === "scratch" ? "A folder of .mp4 files, one per episode, or a LeRobot v3 dataset." : "A LeRobot v3 dataset."}{" "}
            For example <span className="mono">{how === "scratch" ? "/data/kitchen-videos" : "/data/my-dataset"}</span> or <span className="mono">lerobot/aloha_mobile_shrimp</span>.
            Checking adds nothing.</p>
        </form>}
        {error && <p className="msg bad ov-lines" id="new-error" role="alert"><Glyph name="rejected" /><span>{error}</span></p>}

        {found?.kind === "collection" && how && <form onSubmit={(e) => { e.preventDefault(); void look({ source: inside.trim() }); }}>
          <h2>What is there</h2>
          <p>{foundText(found)}</p>
          <label htmlFor="new-inside">Dataset</label>
          <div className="ov-actions ov-field">
            <input id="new-inside" type="text" list="new-datasets" required autoComplete="off" spellCheck={false} value={inside} disabled={locked}
              placeholder={found.datasets[0]} onChange={(e) => setInside(e.target.value)} />
            <button className="btn primary" type="submit" disabled={locked}>Open</button>
          </div>
          <datalist id="new-datasets">{found.datasets.map((d) => <option key={d} value={d} />)}</datalist>
          <p className="meta">Type part of a name to see those that match.</p>
        </form>}

        {found && found.kind !== "collection" && how && <form onSubmit={add}>
          <h2>What is there</h2>
          <p>{foundText(found)}</p>
          {wrongWay ? <>
            <p>{found.kind === "videos" ? "Videos have" : "This dataset has"} no step labels to check.</p>
            <div className="ov-actions"><button type="button" className="btn primary" onClick={() => onForm({ ...form, how: "scratch" })}>Label it from scratch instead</button></div>
          </> : <>
            {how === "scratch" && labelled && <p>This dataset already has step labels.{" "}
              <button type="button" className="linkbtn" onClick={() => onForm({ ...form, how: "check" })}>Check them instead</button></p>}
            <div className="ov-fields">
              {found.kind === "videos" ? <>
                <label htmlFor="new-task">What the robot does in all of them</label>
                <input id="new-task" type="text" required value={form.task} disabled={locked} onChange={(e) => onForm({ ...form, task: e.target.value })}
                  placeholder="Put the cup on the shelf" />
                <label htmlFor="new-name">Name of the new dataset</label>
                <input id="new-name" type="text" required className="mono" value={form.name} disabled={locked} onChange={(e) => onForm({ ...form, name: e.target.value })} />
              </> : <>
                {found.cameras.length > 1 && <>
                  <label htmlFor="new-camera">Camera</label>
                  <select id="new-camera" value={found.camera} disabled={locked} onChange={(e) => void look({ camera: e.target.value, task: found.task })}>
                    {found.cameras.map((c) => <option key={c}>{c}</option>)}</select></>}
                {found.task_count > found.tasks.length && <>
                  <label htmlFor="new-find">Find a task</label>
                  <input id="new-find" type="text" value={find} disabled={locked} aria-describedby="new-find-note" placeholder="Type a word, then press Enter"
                    onChange={(e) => setFind(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void look({ camera: found.camera, find }); } }} />
                  <span /><span className="meta" id="new-find-note">{found.task_count.toLocaleString("en")} tasks; the list has the ones with most episodes.</span></>}
                {(found.tasks.length > 1 || found.task_count > 1) && <>
                  <label htmlFor="new-which">Task</label>
                  <select id="new-which" value={found.task} disabled={locked} onChange={(e) => void look({ camera: found.camera, task: e.target.value })}>
                    {found.tasks.map(([t, n]) => <option key={t} value={t}>{t} ({n})</option>)}</select></>}
                {found.hub && found.left > 0 && <>
                  <label htmlFor="new-count">Episodes</label>
                  <input id="new-count" type="number" min={1} max={found.left} key={found.count} defaultValue={found.count} disabled={locked}
                    onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); } } /* show the new size first */}
                    onBlur={(e) => { const n = Number(e.target.value); if (n >= 1 && n !== found.count) void look({ camera: found.camera, task: found.task, count: n }); }} /></>}
                {how === "check" && <>
                  <label htmlFor="new-by">Who wrote the labels</label>
                  <select id="new-by" value={by} disabled={locked} onChange={(e) => onForm({ ...form, by: e.target.value as LabelsBy })}>
                    <option value="machine">A model, or not sure</option><option value="people">People</option></select></>}
              </>}
            </div>
            <div className="ov-actions">
              <button className="btn primary" type="submit" disabled={locked || running || noRoom || nothing} aria-describedby="new-cost">{addText(found)}</button>
              {adding && <button className="btn" type="button" onClick={() => void act(async () => onRun(await api.stopRun(run.key)))}>Stop</button>}
            </div>
            {!adding && <p className="meta" id="new-cost">
              {found.kind === "videos" || !found.hub ? "Your videos are linked, not copied, and never changed."
                : nothing ? "" : noRoom ? `Not enough space: ${megabytes(found.need_mb)} to download, ${megabytes(found.free_mb!)} free.`
                  : `${megabytes(found.need_mb)} to download from Hugging Face; ${megabytes(found.free_mb!)} free here.`}
              {dataset !== null && dataset.imported > 0 && ` You already have ${dataset.imported} of these episodes; they stay as they are.`}
              {running && " Another run is on; wait for it to end."}</p>}
          </>}
        </form>}

        {adding && <p role="status">{run.stage}{run.detail && `: ${run.detail}`}. You can go on reviewing, or close the app.</p>}
        {mine?.status === "failed" && <p className="msg bad ov-lines" role="alert"><Glyph name="rejected" /><span>{mine.error}</span></p>}
        {mine?.status === "stopped" && <p role="status">Stopped; no episode was added. Files that were downloaded stay, so pressing again goes on from them.</p>}
        {mine?.status === "done" && (mine.refused?.length ?? 0) > 0 && <>
          <p role="status">{mine.added} added. These could not be:</p>
          <p className="msg err ov-lines"><Glyph name="error" /><span>{mine.refused!.join("\n")}</span></p>
          <div className="ov-actions"><button className="btn primary" onClick={() => onLand(mine)}>Continue</button></div>
        </>}
      </div>
    </main>
  );
}
