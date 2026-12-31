import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { Glyph } from "./Glyph";
import { LabelWithClaude } from "./LabelWithClaude";
import { costText, endText, nextStep, runText, verdictText } from "./overviewText";
import type { OverviewData, RunState } from "./types";

const one = (n: number | null) => (n === null ? "–" : n.toFixed(1));

const DEMO_NEXT = `git clone https://github.com/abhishek0093/robocheck.git && cd robocheck   # then docs/usage.md, Install
make review                                                                    # then press New task`;

/** The loop's page for one dataset and task: update the model, see how it does, and what was wrong in the labels it
 *  started from. It covers the review, which stays loaded underneath. */
export function Overview({ taskKey, run, onRun, onClose, onNext, hasNext, onDrafts, demo }: {
  demo: boolean; // the demo trains nothing
  taskKey: string; run: RunState | null; onRun: (run: RunState | null) => void;
  onClose: () => void; onNext: () => void; hasNext: boolean;
  onDrafts: () => void; // Claude Code handed drafts in
}) {
  const [data, setData] = useState<OverviewData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const load = useCallback(() => api.overview(taskKey)
    .then((d) => { setData(d); onRun(d.run); }).catch((err: Error) => setError(err.message)), [taskKey, onRun]);

  // Read again whenever a run moves on to another stage or ends: its results are in the files.
  const stage = run && `${run.status} ${run.stage}`;
  useEffect(() => { void load(); }, [load, stage]);
  useEffect(() => { title.current?.focus(); }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const act = async (action: () => Promise<RunState | null>) => {
    setBusy(true);
    setError(null);
    try {
      onRun(await action());
      await load();
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  };

  const running = run?.status === "running";
  const mine = run?.key === taskKey ? run : null; // the last run may be another task's
  const missing = data?.cost.missing ?? [];
  const off = !data || busy || running || data.blocked !== null || missing.length > 0;
  const failed = !running && endText(mine, data?.current ?? null);
  const cost = data && !off && costText(data);
  const next = data && !demo ? nextStep(data, hasNext) : null; // its button is the primary one
  const btn = (step: string) => `btn${next === step ? " primary" : ""}`;
  const elsewhere = mine?.kind === "label" || mine?.kind === "write"; // these have their own Stop
  const wrote = mine?.kind === "write" ? mine : null;

  const claude = <LabelWithClaude taskKey={taskKey} run={run} onRun={onRun} onDrafts={() => { void load(); onDrafts(); }} first={next === "draft"} />;

  return (
    <main className="overview" aria-labelledby="ov-title">
      <header className="bar">
        <span className="wordmark">robocheck</span>
        <span className="spacer" />
        <button className="btn" onClick={onClose}>Back to review <kbd>Esc</kbd></button>
      </header>
      <div className="ov-page">
        <h1 id="ov-title" ref={title} tabIndex={-1}>{data ? `${data.dataset.split("/").pop()} · ${data.task}` : "Overview"}</h1>
        {error && <p className="msg bad" role="alert"><Glyph name="rejected" />{error}</p>}
        {data && <>
          <p>
            <span className="num">{data.reviewed}</span> of <span className="num">{data.episodes}</span> episodes reviewed
            {data.newest !== null && <> · <span className="num">{data.new}</span> new since Model {data.newest}</>}
            {data.left_out > 0 && <> · <span className="num">{data.left_out}</span> left out (rejected, or with no approved step)</>}
          </p>
          <div className="ov-actions">
            <button className={btn("review")} disabled={!hasNext} onClick={onNext}>Review next episode</button>
          </div>
          {demo && <>
            <p>This demo covers the review only. With your own videos or dataset, Claude can draft the labels from your guide, a model learns from your fixes here and drafts the next episodes, and you write a labelled dataset:</p>
            <pre className="mono">{DEMO_NEXT}</pre>
          </>}
          {data.unreadable.map((u) => (
            <p key={u.episode} className="msg err"><Glyph name="error" />
              <span>ep {u.episode}{u.test ? " (a test episode, missing from the scores)" : ""}: {u.problem}.</span></p>
          ))}

          {!demo && !data.labelled && claude}
          {!demo && <section aria-labelledby="train-title">
            <h2 id="train-title">Train a model on your reviews</h2>
            <p className="meta">A small model on V-JEPA 2.1 video features learns from your finished reviews on this computer, then drafts the next episodes.</p>
            <div className="ov-actions">
              {running && !elsewhere
                ? <button className="btn" disabled={busy} onClick={() => void act(() => api.stopRun(run.key))}>Stop</button>
                : <button className={btn("train")} disabled={off} aria-describedby="ov-why" onClick={() => void act(() => api.startRun(taskKey))}>
                    {data.cost.download_gb ? "Download and train" : "Update model"}</button>}
            </div>
            <div id="ov-why" className="meta" aria-live="polite">
              {running && <p>{runText(run)}{!mine && " (another task)"}</p>}
              {failed && <p>{failed}</p>}
              {!running && (missing.length > 0
                ? <p>The model packages are not installed ({missing.join(", ")}). Run <code className="mono">{data.cost.install}</code>, then press again.{" "}
                    <button className="linkbtn" onClick={() => void navigator.clipboard.writeText(data.cost.install)}>Copy</button>{" "}
                    <button className="linkbtn" onClick={() => void load()}>Check again</button></p>
                : data.blocked && <p>{data.blocked}{/[.!]$/.test(data.blocked) ? "" : "."}</p>)}
              {cost && <p>{cost}</p>}
            </div>
          </section>}
          {!demo && <section aria-labelledby="write-title">
            <h2 id="write-title">Write the labelled dataset</h2>
            <p className="meta">Makes a new LeRobot v3 folder in <span className="mono">exports/</span> with the labels of your finished reviews
              ({data.finished} in this task). The dataset itself is not changed.</p>
            <div className="ov-actions">
              <button className={btn("write")} disabled={busy || running || data.finished === 0} onClick={() => void act(() => api.writeDataset(taskKey))}>
                Write labelled dataset</button>
              {wrote && running && <button className="btn" disabled={busy} onClick={() => void act(() => api.stopRun(taskKey))}>Stop</button>}
            </div>
            {wrote?.status === "failed" && <p className="msg bad ov-lines" role="alert"><Glyph name="rejected" /><span>{wrote.error}</span></p>}
            {wrote?.status === "done" && <>
              <p role="status">Written to <span className="mono">{wrote.out}</span>: {wrote.episodes} {wrote.episodes === 1 ? "episode has" : "episodes have"} your
                labels. All others are as they were; the list is in <span className="mono">robocheck-labels.json</span> there.</p>
              {(wrote.left_out?.length ?? 0) > 0 && <p className="msg err ov-lines"><Glyph name="error" /><span>Left out:{"\n"}{wrote.left_out!.join("\n")}</span></p>}
              <p>The folder links to the videos on this computer. Before you move or upload it, make a full copy, or the videos stay behind:</p>
              <pre className="mono">{wrote.copy}</pre>
            </>}
          </section>}
          {!demo && data.labelled && claude}

          <h2>Model scores</h2>
          {verdictText(data) && <p>{verdictText(data)}</p>}
          {data.scores.length === 0 ? <p className="meta">No scores yet. Every fourth episode is kept for testing: it scores models and never trains them.</p> : <>
            <table>
              <thead><tr><th scope="col">Labels</th><th scope="col">Learned from</th>
                {data.test.map((ep) => <th scope="col" className="n" key={ep}>ep {ep}</th>)}
                <th scope="col" className="n">Mean</th><th scope="col"><span className="sr-only">In use</span></th></tr></thead>
              <tbody>{data.scores.map((r) => (
                <tr key={r.name}>
                  <th scope="row">{r.name}</th>
                  <td>{r.trained_on ? `${r.trained_on} episodes` : ""}</td>
                  {data.test.map((ep) => <td className="n" key={ep}>{one(r.scores[ep] ?? null)}</td>)}
                  <td className="n"><b>{one(r.mean)}</b></td>
                  <td>{r.in_use ? "In use" : r.number !== null &&
                    <button className="linkbtn" disabled={busy || running} onClick={() => void act(() => api.useModel(taskKey, r.number!))}>
                      Use this model</button>}</td>
                </tr>))}
              </tbody>
            </table>
            <p className="meta">Scores run from 0 to 100: how many steps have the right name and at least half the right time (segment F1).
              Only test episodes count, {data.test.length} so far; no model trains on them. Labels that a review started from score higher than they
              would have on their own.</p>
          </>}

          {data.labelled && <h2>What was wrong in the dataset's labels</h2>}
          {!data.labelled ? null : data.errors.episodes === 0 ? <p className="meta">Nothing to count yet. Finished reviews are compared with the labels the dataset came with.</p> : <>
            <table className="narrow">
              <thead><tr><th scope="col">Mistake</th><th scope="col" className="n">Steps</th></tr></thead>
              <tbody>{data.errors.kinds.map(([kind, n]) => <tr key={kind}><th scope="row">{kind}</th><td className="n">{n}</td></tr>)}</tbody>
            </table>
            <p className="meta">In {data.errors.episodes} reviewed {data.errors.episodes === 1 ? "episode" : "episodes"}. The
              dataset's labels were written by {data.labels_by === "people" ? "people" : "a machine"}, as given when it was added.</p>
          </>}
          {data.renamed.length > 0 && <>
            <h2>Most-corrected step names</h2>
            <table>
              <thead><tr><th scope="col">Dataset's label</th><th scope="col">Your name</th><th scope="col" className="n">Times</th></tr></thead>
              <tbody>{data.renamed.map(([a, b, n]) => <tr key={`${a}\n${b}`}><td>{a}</td><td>{b}</td><td className="n">{n}</td></tr>)}</tbody>
            </table>
          </>}
          {data.fixes.length > 0 && <>
            <h2>Fixes per episode, by draft</h2>
            <table className="narrow">
              <thead><tr><th scope="col">Review started from</th><th scope="col" className="n">Episodes</th><th scope="col" className="n">Steps fixed, on average</th></tr></thead>
              <tbody>{data.fixes.map(([name, n, mean]) => <tr key={name}><th scope="row">{name}</th><td className="n">{n}</td><td className="n">{mean.toFixed(1)}</td></tr>)}</tbody>
            </table>
          </>}
          {data.names.length > 0 && <>
            <h2>Step names the model learns</h2>
            <table>
              <thead><tr><th scope="col">Name</th><th scope="col" className="n">Steps</th><th scope="col">Also stands for</th></tr></thead>
              <tbody>{data.names.map(([name, n, texts]) => <tr key={name}><th scope="row">{name}</th><td className="n">{n}</td><td className="meta">{texts.join(" · ")}</td></tr>)}</tbody>
            </table>
            {data.names_file && <p className="meta">To split or join names, edit <span className="mono">{data.names_file}</span>. Your changes are kept.</p>}
          </>}
        </>}
      </div>
    </main>
  );
}
