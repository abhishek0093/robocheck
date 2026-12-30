import type { LabelPage, LabelRun, OverviewData, RunState } from "./types";

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** How the newest model did, in words; null before there is one to compare. */
export function verdictText(o: OverviewData): string | null {
  const v = o.verdict;
  if (!v) return null;
  const old = v.old === "Dataset labels" ? "the dataset's labels" : v.old;
  if (v.verdict === "few") return `${o.min_test} test episodes are needed to judge ${v.new}, ${v.of} so far.`;
  if (v.verdict === "close") return `Too close to call: ${v.new} and ${old} score about the same on the ${v.of} test episodes.`;
  if (v.verdict === "better") return `${v.new} matches your labels better than ${old} on ${v.won} of ${v.of} test episodes.`;
  const kept = v.in_use ? "" : o.current ? ` Model ${o.current} stays in use.` : " It is not used for drafts.";
  return `${v.new} did worse than ${old} on ${v.won} of ${v.of} test episodes.${kept}`;
}

/** What pressing the button costs, said before the press; null when there is nothing to wait for. */
export function costText(o: OverviewData): string | null {
  const c = o.cost, parts = [];
  if (c.download_gb) parts.push(`Downloads the video model once (${c.download_gb} GB).`);
  if (c.minutes) parts.push(`Reading the reviewed videos takes about ${plural(c.minutes, "minute")}.`);
  if (c.drafts && c.draft_minutes) parts.push(`Then ${plural(c.drafts, "draft")}, about ${plural(c.draft_minutes, "minute")}.`);
  return parts.length ? `${parts.join(" ")} Times are from an M1 Pro; yours may differ. You can keep reviewing.` : null;
}

/** The one line that says how far a run is or how it ended. */
export function runText(run: RunState): string {
  if (run.kind === "label") {
    if (run.status === "running") return ["Drafting labels with Claude", run.detail].filter(Boolean).join(" · ");
    if (run.status !== "done") return "Labelling with Claude stopped";
    return `${plural(run.drafted ?? 0, "draft")} by Claude ready${run.failed ? `, ${run.failed} failed` : ""}`;
  }
  if (run.status === "running") return [`Updating model · ${run.stage.toLowerCase()}`, run.detail].filter(Boolean).join(" ");
  if (run.status === "failed") return "Model update failed";
  if (run.status === "stopped") return "Model update stopped";
  return run.verdict ? `Model ${run.number} is ready` : "New drafts are ready";
}

/** The Overview's sentence under the button for a run that ended badly; null for the others. */
export function endText(run: RunState | null, current: number | null): string | null {
  if (!run || run.kind === "label" || (run.status !== "failed" && run.status !== "stopped")) return null;
  const kept = current ? ` Model ${current} is in use.` : "";
  if (run.status === "stopped") return `Stopped.${kept} Videos already read are kept.`;
  return `${run.stage || "The run"} failed: ${run.error}.${kept} The log is ${run.log}.`;
}

/** What pressing the labelling button sends and costs, said beside it. */
export function sendText(p: LabelPage): string {
  const shown = p.episodes.length <= 8 ? `ep ${p.episodes.join(", ")}; ` : "";
  const cost = p.cost === null ? "" : ` The pictures cost about $${p.cost.toFixed(2)} at list price; Claude's thinking and answers add to that.`;
  return `Sends still frames of ${plural(p.episodes.length, "episode")} (${shown}${p.minutes.toFixed(1)} minutes of video) and this guide to Anthropic, `
    + `billed to your API key.${cost}`;
}

/** How far a labelling run is; now in seconds since 1970. */
export function progressText(r: LabelRun, now: number): string {
  const done = r.episodes.filter((e) => e.state !== "left").length, s = r.started ? Math.max(0, Math.round(now - r.started)) : 0;
  const time = s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
  return `Claude is drafting: ${done} of ${r.episodes.length} done, ${time} so far. You can go on reviewing, or close the app.`;
}

/** Why a labelling run that is over did not get to every episode; null when it did. */
export function stoppedText(r: LabelRun, error: string | null): string | null {
  if (!r.episodes.some((e) => e.state === "left")) return null;
  const kept = r.drafted ? `Stopped after ${plural(r.drafted, "draft")}, which ${r.drafted === 1 ? "is" : "are"} kept.` : "Stopped before any draft was made.";
  const why = error ?? r.stopped;
  return why ? `${kept} ${why}${/[.!]$/.test(why) ? "" : "."}` : kept;
}

/** One episode of a labelling run. on: the run is going, and this is the first one left. */
export function episodeText(e: LabelRun["episodes"][number], running: boolean, on: boolean): string {
  if (e.state === "drafted") return `${plural(e.steps ?? 0, "step")} drafted`;
  if (e.state === "failed") return `Failed: ${e.why}`;
  return !running ? "Not drafted" : on ? "Claude is working on it" : "Waiting";
}
