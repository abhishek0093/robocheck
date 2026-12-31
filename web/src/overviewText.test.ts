import { describe, expect, it } from "vitest";
import { costText, endText, episodeText, handoffText, nextStep, notYetText, progressText, runText, sendText, stoppedText, verdictText } from "./overviewText";
import type { LabelPage, LabelRun, OverviewData, RunState } from "./types";

const page = (o: object) => ({ min_test: 4, current: 2, verdict: null,
  cost: { download_gb: 0, minutes: 0, drafts: 0, draft_minutes: 0, missing: [], install: "make install-ml" }, ...o }) as unknown as OverviewData;
const verdict = (v: object) => ({ won: 3, of: 4, new: "Model 3", old: "Model 2", in_use: true, ...v });
const run = (r: object) => ({ status: "running", key: "k", stage: "Reading video", detail: "5 of 16", log: "models/k/log.txt", ...r }) as RunState;

describe("verdictText", () => {
  it("says who did better, in words", () => {
    expect(verdictText(page({}))).toBeNull();
    expect(verdictText(page({ verdict: verdict({ verdict: "better" }) })))
      .toBe("Model 3 matches your labels better than Model 2 on 3 of 4 test episodes.");
    expect(verdictText(page({ verdict: verdict({ verdict: "worse", in_use: false }) })))
      .toBe("Model 3 did worse than Model 2 on 3 of 4 test episodes. Model 2 stays in use.");
    expect(verdictText(page({ current: 3, verdict: verdict({ verdict: "worse" }) }))).not.toContain("stays in use");
    expect(verdictText(page({ current: null, verdict: verdict({ verdict: "worse", old: "Dataset labels", in_use: false }) })))
      .toBe("Model 3 did worse than the dataset's labels on 3 of 4 test episodes. It is not used for drafts.");
    expect(verdictText(page({ verdict: verdict({ verdict: "close", won: 0 }) }))).toContain("Too close to call");
    expect(verdictText(page({ verdict: verdict({ verdict: "few", won: 0, of: 2 }) })))
      .toBe("4 test episodes are needed to judge Model 3, 2 so far.");
  });
});

describe("costText", () => {
  it("names the download and the minutes, or nothing", () => {
    expect(costText(page({}))).toBeNull();
    const text = costText(page({ cost: { download_gb: 5.2, minutes: 21, drafts: 1, draft_minutes: 1 } }));
    expect(text).toContain("5.2 GB");
    expect(text).toContain("about 21 minutes. Then 1 draft, about 1 minute.");
  });
});

describe("runText and endText", () => {
  it("follow a run to its end", () => {
    expect(runText(run({}))).toBe("Updating model · reading video 5 of 16");
    expect(runText(run({ stage: "Scoring", detail: "" }))).toBe("Updating model · scoring");
    expect(runText(run({ status: "done", number: 3, verdict: "better" }))).toBe("Model 3 is ready");
    expect(runText(run({ status: "done", number: 3, verdict: null }))).toBe("New drafts are ready");
    expect(endText(run({}), 2)).toBeNull();
    expect(endText(run({ status: "stopped" }), null)).toBe("Stopped. Videos already read are kept.");
    expect(endText(run({ status: "failed", stage: "Training", error: "out of memory" }), 2))
      .toBe("Training failed: out of memory. Model 2 is in use. The log is models/k/log.txt.");
  });
});

describe("labelling with Claude", () => {
  const labelling = (r: object) => run({ kind: "label", stage: "Drafting labels", detail: "2 of 4", ...r });
  it("follows a run to its end", () => {
    expect(runText(labelling({}))).toBe("Drafting labels with Claude · 2 of 4");
    expect(runText(labelling({ status: "done", drafted: 1, failed: 0 }))).toBe("1 draft by Claude ready");
    expect(runText(labelling({ status: "done", drafted: 3, failed: 1 }))).toBe("3 drafts by Claude ready, 1 failed");
    expect(runText(labelling({ status: "failed" }))).toBe("Labelling with Claude stopped");
    expect(endText(labelling({ status: "failed", error: "no credit" }), 2)).toBeNull(); // said in Claude's own section
  });
  it("says how far a run is, or why it ended early", () => {
    const left = { episode: 2, state: "left" as const };
    const r: LabelRun = { number: 1, drafted: 1, cost: null, started: 100, stopped: null,
      episodes: [{ episode: 0, state: "drafted", steps: 7 }, { episode: 1, state: "failed", why: "declined" }, left] };
    expect(progressText(r, 175)).toContain("2 of 3 done, 1 min 15 s so far.");
    expect(progressText({ ...r, started: null }, 175)).toContain("0 s so far");
    expect(stoppedText(r, null)).toBe("Stopped after 1 draft, which is kept.");
    expect(stoppedText({ ...r, drafted: 0, stopped: "No credit" }, null)).toBe("Stopped before any draft was made. No credit.");
    expect(stoppedText(r, "It broke.")).toBe("Stopped after 1 draft, which is kept. It broke.");
    expect(stoppedText({ ...r, episodes: r.episodes.slice(0, 2) }, null)).toBeNull();
    expect(r.episodes.map((e) => episodeText(e, true, e === left))).toEqual(["7 steps drafted", "Failed: declined", "Claude is working on it"]);
    expect([episodeText(left, true, false), episodeText(left, false, true)]).toEqual(["Waiting", "Not drafted"]);
  });
  it("says what is sent, where and for how much", () => {
    const page = { episodes: [0, 2], minutes: 1.25, cost: 0.123 } as LabelPage;
    expect(sendText(page)).toContain("still frames of 2 episodes (ep 0, 2; 1.3 minutes of video) and this guide to Anthropic, billed to your API key.");
    expect(sendText(page)).toContain("about $0.12");
    expect(sendText({ ...page, episodes: Array(9).fill(1), cost: null })).not.toMatch(/ep 1|\$/);
  });
});

describe("the whole loop", () => {
  const o = (x: object) => page({ labelled: false, to_review: 0, finished: 0, blocked: "Review 4 more", ...x });
  it("offers one next step at a time", () => {
    expect(nextStep(o({}), true)).toBe("draft");
    expect(nextStep(o({ labelled: true }), true)).toBe("review");
    expect(nextStep(o({ to_review: 4 }), true)).toBe("review");
    expect(nextStep(o({ finished: 4, blocked: null }), true)).toBe("train");
    expect(nextStep(o({ finished: 4, blocked: "No new reviews since Model 1" }), true)).toBe("review");
    expect(nextStep(o({ finished: 9, blocked: "No new reviews since Model 1" }), false)).toBe("write");
  });
  it("says how adding and writing go, never as a model update", () => {
    expect(runText(run({ kind: "add", stage: "Downloading", detail: "5 of 20 MB" }))).toBe("Adding data · downloading · 5 of 20 MB");
    expect(runText(run({ kind: "add", status: "done", added: 1 }))).toBe("1 episode added");
    expect(runText(run({ kind: "write", status: "failed" }))).toBe("Writing the dataset failed");
    expect(endText(run({ kind: "add", status: "failed", error: "x" }), null)).toBeNull();
  });
  it("says that a first model waits behind the AI drafts", () => {
    const v = verdict({ verdict: "few", won: 0, of: 1, new: "Model 1", old: "AI drafts", in_use: false });
    expect(verdictText(page({ verdict: v }))).toContain("press Use this model");
    expect(verdictText(page({ verdict: { ...v, in_use: true } }))).not.toContain("press");
  });
  it("says why drafting can't start", () => {
    expect(notYetText("The guide: list the steps", true)).toBe("Not ready yet. The guide: list the steps.");
    expect(notYetText(null, true)).toContain("Another run is on");
    expect(notYetText(null, false)).toBeNull();
  });
  it("says who sends what with Claude Code", () => {
    expect(handoffText([0, 1])).toContain("still frames of 2 episodes (ep 0, 1)");
  });
});
