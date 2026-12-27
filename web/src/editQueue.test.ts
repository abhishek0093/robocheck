import { describe, expect, it } from "vitest";
import { EditQueue } from "./editQueue";
import type { Applied, Edit, ReviewFile } from "./types";

// A fake document is just a revision-like counter in `revision`; each applied edit bumps it.
const doc = (n: number) => ({ revision: n }) as unknown as ReviewFile;
const snap = (n: number) => ({ doc: doc(n), view: {}, changed: true }) as unknown as Applied;
const edit = (id: string): Edit => ({ op: "set_status", id, status: "approved" });

function harness(fail: (id: string, attempt: number) => { status: number; message: string } | null) {
  let current = doc(0);
  const seenDocs: number[] = [];
  const log: string[] = [];
  const attempts: Record<string, number> = {};
  const q = new EditQueue({
    apply: async (d, e) => {
      const id = (e as { id: string }).id;
      attempts[id] = (attempts[id] ?? 0) + 1;
      seenDocs.push(d.revision);
      await new Promise((r) => setTimeout(r, 1));
      const err = fail(id, attempts[id]);
      if (err) throw err;
      return snap(d.revision + 1);
    },
    current: () => current,
    applied: (s, e) => {
      current = s.doc;
      log.push(`applied ${(e as { id: string }).id}`);
    },
    blocked: (m, e) => log.push(`blocked ${(e as { id: string }).id}: ${m}`),
    failed: (m, e, dropped) => log.push(`failed ${(e as { id: string }).id}: ${m} (dropped ${dropped})`),
    signedOut: () => log.push("signed out"),
  });
  const idle = async () => {
    while (q.busy) await new Promise((r) => setTimeout(r, 2));
  };
  return { q, log, seenDocs, idle, current: () => current };
}

describe("EditQueue", () => {
  it("applies rapid edits in order, each on the document the previous one returned", async () => {
    const h = harness(() => null);
    ["a", "b", "c", "d"].forEach((id) => h.q.push(edit(id)));
    await h.idle();
    expect(h.log).toEqual(["applied a", "applied b", "applied c", "applied d"]);
    expect(h.seenDocs).toEqual([0, 1, 2, 3]);
  });

  it("reports a blocked edit and carries on with the next one", async () => {
    const h = harness((id) => (id === "b" ? { status: 422, message: "Extend Episode 2.3 first" } : null));
    ["a", "b", "c"].forEach((id) => h.q.push(edit(id)));
    await h.idle();
    expect(h.log).toEqual(["applied a", "blocked b: Extend Episode 2.3 first", "applied c"]);
  });

  it("stops on a server failure, keeps earlier edits, drops later ones, and retries the failed one", async () => {
    const h = harness((id, attempt) => (id === "b" && attempt === 1 ? { status: 0, message: "Server not responding" } : null));
    ["a", "b", "c"].forEach((id) => h.q.push(edit(id)));
    await h.idle();
    expect(h.log).toEqual(["applied a", "failed b: Server not responding (dropped 1)"]);
    expect(h.current().revision).toBe(1);
    expect(h.q.stopped).toBe(true);
    expect(h.q.push(edit("d"))).toBe(false);
    h.q.retry();
    await h.idle();
    expect(h.log.at(-1)).toBe("applied b");
    expect(h.q.stopped).toBe(false);
  });

  it("drops queued edits when the session ends", async () => {
    const h = harness((id) => (id === "a" ? { status: 401, message: "Sign in again" } : null));
    ["a", "b"].forEach((id) => h.q.push(edit(id)));
    await h.idle();
    expect(h.log).toEqual(["signed out"]);
  });

  it("drops the answer of an edit that was in flight when the reviewer left the video", async () => {
    const h = harness((id) => (id === "late failure" ? { status: 0, message: "Server not responding" } : null));
    for (const id of ["left behind", "late failure"]) {
      h.q.push(edit(id));
      h.q.clear();
      h.q.push(edit(`after ${id}`));
      await h.idle();
    }
    expect(h.log).toEqual(["applied after left behind", "applied after late failure"]);
    expect(h.q.stopped).toBe(false);
  });
});
