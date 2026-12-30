import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "./api";
import { Glyph } from "./Glyph";
import { episodeText, progressText, sendText, stoppedText } from "./overviewText";
import type { LabelPage, RunState } from "./types";

/** The Overview's section for drafting labels with Claude: paste an API key, write the guide, send. */
export function LabelWithClaude({ taskKey, run, onRun }: {
  taskKey: string; run: RunState | null; onRun: (run: RunState | null) => void;
}) {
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
  const n = page.episodes.length, last = page.last;
  const starting = drafting && mine.stage === "Starting"; // last is still the run before it
  const stopped = last && !drafting && stoppedText(last, mine?.status === "failed" ? mine.error ?? null : null);
  const on = last?.episodes.find((e) => e.state === "left");
  return (
    <section aria-labelledby="claude-title">
      <h2 id="claude-title">Draft labels with Claude</h2>
      {error && <p className="msg bad" role="alert"><Glyph name="rejected" />{error}</p>}
      {!page.key_saved || changing ? <form className="ov-key" onSubmit={saveKey}>
        {!page.key_saved && <p>Claude can draft the steps of episodes you have not reviewed, following a guide you write. Paste your
          Anthropic API key to turn this on.</p>}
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
        <label htmlFor="claude-guide">Labelling guide</label>
        <p className="meta" id="claude-guide-note">Say what the videos show, each step with when it starts and ends, special cases, and how exact to be.
          Claude uses only the step names you list. Saved as you go.</p>
        <textarea id="claude-guide" rows={10} value={guide ?? ""} aria-describedby="claude-guide-note" onChange={(e) => setGuide(e.target.value)}
          onBlur={() => void keep().catch((err: Error) => setError(err.message)) /* not act: it would disable the button being clicked */} />
        {page.guide_problem && <p className="meta">{page.guide_problem}.</p>}
        <div className="ov-actions">
          <button className="btn" disabled={busy || running || n === 0 || page.guide_problem !== null} aria-describedby="claude-sends"
            onClick={() => void act(async () => { await keep(); onRun(await api.startLabel(taskKey, page.episodes)); })}>
            {!page.pilot ? `Draft the other ${n} ${n === 1 ? "episode" : "episodes"}` : `Try it on ${n} ${n === 1 ? "episode" : "episodes"}`}</button>
          {drafting && <button className="btn" disabled={busy} onClick={() => void act(async () => onRun(await api.stopRun(taskKey)))}>Stop</button>}
        </div>
        <p className="meta" id="claude-sends" hidden={drafting}>{n === 0 ? "Every episode has a review or a draft by Claude." : sendText(page)}</p>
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
