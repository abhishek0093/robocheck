import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "./api";
import { Glyph } from "./Glyph";
import { episodeText, handoffText, notYetText, progressText, sendText, stoppedText } from "./overviewText";
import type { LabelPage, RunState } from "./types";

type Way = "api" | "code";

/** The Overview's section for drafting labels with Claude: write the guide, then send it with an API key, or have your own
 *  Claude Code do it. first: this is the task's next step, so its button is the page's primary one. */
export function LabelWithClaude({ taskKey, run, onRun, onDrafts, first }: {
  taskKey: string; run: RunState | null; onRun: (run: RunState | null) => void; onDrafts: () => void; first: boolean;
}) {
  const [chosen, setWay] = useState<Way | null>(null);
  const [page, setPage] = useState<LabelPage | null>(null);
  const [guide, setGuide] = useState<string | null>(null); // as typed
  const [key, setKey] = useState("");
  const [changing, setChanging] = useState(false); // replacing a saved key
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const running = run?.status === "running"; // any run: there is one at a time
  const mine = run?.kind === "label" && run.key === taskKey ? run : null;
  const drafting = running && mine !== null;
  const stage = run && `${run.status} ${run.stage} ${run.detail}`; // detail: the next episode's turn

  // Read again when a run moves on or ends. The guide being typed is never replaced.
  useEffect(() => {
    api.labelPage(taskKey).then((p) => { setPage(p); setGuide((g) => g ?? p.guide); })
      .catch((err: Error) => setError(err.message));
  }, [taskKey, stage]);

  // The guide is kept when the box is left, and when the page is closed with it open.
  const typed = useRef<{ saved: string | null; text: string | null }>({ saved: null, text: null });
  if (page && typed.current.saved === null) typed.current.saved = page.guide;
  typed.current.text = guide;
  const saving = useRef<Promise<void>>(Promise.resolve()); // one after another, so a run waits for the guide it follows
  const keep = useCallback(() => {
    saving.current = saving.current.catch(() => {}).then(async () => {
      const { saved, text } = typed.current;
      if (text === null || text === saved) return;
      setPage(await api.saveGuide(taskKey, text));
      typed.current.saved = text;
    });
    return saving.current;
  }, [taskKey]);
  useEffect(() => () => { void keep().catch(() => {}); }, [keep]);

  useEffect(() => { // and shortly after typing stops, so what the guide still lacks is up to date
    const timer = window.setTimeout(() => void keep().catch((err: Error) => setError(err.message)), 800);
    return () => clearTimeout(timer);
  }, [guide, keep]);

  // Claude Code answers from outside the app: look every few seconds while a folder waits for it.
  const tell = useRef(onDrafts);
  tell.current = onDrafts; // not in the list below: a new one at every redraw would start the wait again each time
  const waiting = page?.handoff != null, number = page?.last?.number ?? 0;
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => void api.labelPage(taskKey).then((p) => {
      setPage(p);
      if ((p.last?.number ?? 0) !== number) tell.current();
    }).catch(() => {}), 3000);
    return () => clearInterval(timer);
  }, [waiting, number, taskKey]);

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
  const saveKey = (e: FormEvent) => {
    e.preventDefault();
    void act(async () => {
      await api.saveClaudeKey(key);
      setKey("");
      setChanging(false);
      setPage(await api.labelPage(taskKey));
    });
  };

  if (!page) return error && <p className="msg bad" role="alert"><Glyph name="rejected" />{error}</p>;
  const last = page.last, handoff = page.handoff;
  const way = chosen ?? (handoff && !page.key_saved ? "code" : "api");
  const next = way === "code" ? page.episodes.slice(0, page.batch) : page.episodes, n = next.length;
  const starting = drafting && mine.stage === "Starting"; // last is still the run before it
  const stopped = last && !drafting && stoppedText(last, mine?.status === "failed" ? mine.error ?? null : null);
  const on = last?.episodes.find((e) => e.state === "left");
  const why = drafting || n === 0 ? null : notYetText(page.guide_problem, running); // why the button is off
  const notYet = busy || running || page.guide_problem !== null;
  const noButtons = way === "api" && (!page.key_saved || changing);
  const count = (k: number) => `${k} ${k === 1 ? "episode" : "episodes"}`;
  const send = (episodes: number[]) => act(async () => {
    await keep();
    if (way === "api") onRun(await api.startLabel(taskKey, episodes));
    else setPage(await api.prepareHandoff(taskKey, episodes));
  });
  const buttons = <>
    <div className="ov-actions">
      <button className={`btn${first ? " primary" : ""}`} disabled={notYet || n === 0} aria-describedby="claude-why claude-sends" onClick={() => void send(next)}>
        {way === "code" ? (busy ? "Making the pictures" : `Prepare ${count(n)}`) : page.pilot ? `Try it on ${count(n)}` : n === 1 ? "Draft the last episode" : `Draft the other ${count(n)}`}</button>
      {page.again.length > 0 && <button className="btn" disabled={notYet} onClick={() => void send(page.again)}
        title={`ep ${page.again.join(", ")}`}>Try the changed guide on {count(page.again.length)}</button>}
      {drafting && <button className="btn" disabled={busy} onClick={() => void act(async () => onRun(await api.stopRun(taskKey)))}>Stop</button>}
    </div>
    {why && <p className="msg err" id="claude-why"><Glyph name="error" /><span>{why}</span></p>}
    <p className="meta" id="claude-sends" hidden={drafting}>{n === 0 ? "Every episode has a review or a draft by Claude."
      : way === "code" ? handoffText(next) : sendText(page)}</p>
  </>;
  return (
    <section aria-labelledby="claude-title">
      <h2 id="claude-title">Draft labels with Claude</h2>
      {error && <p className="msg bad" role="alert"><Glyph name="rejected" />{error}</p>}
      <label htmlFor="claude-guide">Labelling guide</label>
      <p className="meta" id="claude-guide-note">Say what the videos show, each step with when it starts and ends, special cases, and how exact to be.
        Claude uses only the step names you list. Saved as you go.</p>
      <textarea id="claude-guide" rows={10} value={guide ?? ""} aria-describedby="claude-guide-note" onChange={(e) => setGuide(e.target.value)}
        onBlur={() => void keep().catch((err: Error) => setError(err.message)) /* not act: it would disable the button being clicked */} />
      {noButtons && page.guide_problem && <p className="meta">{page.guide_problem}.</p>}

      <fieldset className="ov-choice" disabled={busy || drafting}>
        <legend>How to send it</legend>
        <label><input type="radio" name="way" checked={way === "api"} onChange={() => { setError(null); setWay("api"); }} />
          <span><b>With an API key</b><span className="meta">robocheck asks Claude and shows the drafts here. Anthropic bills the key's account.</span></span></label>
        <label><input type="radio" name="way" checked={way === "code"} onChange={() => { setError(null); setWay("code"); }} />
          <span><b>With Claude Code</b><span className="meta">For a Pro or Max plan, with no API key. You paste one line into your terminal, and your own Claude Code writes the drafts.</span></span></label>
      </fieldset>

      {way === "api" && (noButtons ? <form className="ov-key" onSubmit={saveKey}>
        <label htmlFor="claude-key">Anthropic API key</label>
        <div className="ov-actions">
          <input id="claude-key" type="password" autoComplete="off" spellCheck={false} value={key} onChange={(e) => setKey(e.target.value)}
            aria-describedby="claude-key-note" required />
          <button className="btn" type="submit" disabled={busy}>{busy ? "Checking" : "Save key"}</button>
          {changing && <button className="btn" type="button" onClick={() => { setChanging(false); setKey(""); setError(null); }}>Cancel</button>}
        </div>
        <p className="meta" id="claude-key-note">Make one in the <a href="https://platform.claude.com/settings/keys" target="_blank" rel="noreferrer">Claude
          Console</a>; it needs credit there. Saving checks it with Anthropic and sends no video. It is kept in a private file on this
          computer, outside this project, and everyone who signs in to this copy of robocheck can use it.</p>
      </form> : <>
        <p className="meta">API key saved. <button className="linkbtn" onClick={() => setChanging(true)}>Change</button>{" "}
          <button className="linkbtn" disabled={busy} onClick={() => void act(async () => {
            await api.removeClaudeKey();
            setPage(await api.labelPage(taskKey));
          })}>Remove</button></p>
        {buttons}
      </>)}
      {way === "code" && <>
        {handoff && <div className="ov-paste">
          <p>{count(handoff.episodes.length)} ready (ep {handoff.episodes.join(", ")}). Paste this into a terminal where <a
            href="https://code.claude.com/docs" target="_blank" rel="noreferrer">Claude Code</a> is installed and signed in:</p>
          <pre className="mono">{handoff.line}</pre>
          <div className="ov-actions"><button className="btn" onClick={() => void navigator.clipboard.writeText(handoff.line)}>Copy</button></div>
          <p className="meta">Claude Code asks before it writes files and before it hands the answers back; keep those questions on. The drafts
            appear here when it is done.</p>
          <p role="status">{handoff.answered} of {handoff.episodes.length} answered so far.</p>
        </div>}
        {buttons}
      </>}

      {starting ? <p role="status">Starting…</p> : last && <>
        {drafting && <p role="status">{progressText(last, Date.now() / 1000)}</p>}
        {stopped && <p className="msg bad" role="alert"><Glyph name="rejected" /><span>{linked(stopped)}</span></p>}
        {!drafting && last.drafted > 0 && <p>Last run: <span className="num">{last.drafted}</span> drafted
          {last.cost !== null && <>, about <span className="num">${last.cost.toFixed(2)}</span></>}.
          They open as "AI draft {last.number}". Fix them in the review, then improve the guide.</p>}
        {(drafting || last.drafted > 0 || !stopped) && <div className="ov-run"><table className="narrow">
          <thead><tr><th scope="col">Episode</th><th scope="col">Draft</th></tr></thead>
          <tbody>{last.episodes.map((e) => <tr key={e.episode}><th scope="row" className="mono">ep {e.episode}</th><td>{episodeText(e, drafting, e === on)}</td></tr>)}</tbody>
        </table></div>}
      </>}
    </section>
  );
}

/** Text with its web address as a link. */
function linked(text: string) {
  return text.split(/(https:\/\/[^\s,]+)/).map((part, i) => (i % 2 ? <a key={i} href={part} target="_blank" rel="noreferrer">{part}</a> : part));
}
