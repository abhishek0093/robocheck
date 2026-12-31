import type { Found } from "./types";

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

export const megabytes = (mb: number) => (mb >= 10_000 ? `${Math.round(mb / 1000)} GB` : `${mb} MB`);

/** One line on what Check found. */
export function foundText(f: Found): string {
  if (f.kind === "videos") return `${plural(f.videos, "video")}, ${f.width}x${f.height}.`;
  if (f.kind === "collection") return `${f.source} is a collection of ${plural(f.datasets.length, "dataset")}. Choose one.`;
  const labels = !f.labelled ? "no step labels" : f.hub ? "a column for step labels" : "step labels"; // the Hub's are read when they come
  return `LeRobot v3 dataset ${f.name}: ${plural(f.episodes, "episode")}, ${labels}.${f.task_count === 1 ? ` Task: ${f.task}.` : ""}`;
}

/** The last button. */
export function addText(f: Exclude<Found, { kind: "collection" }>): string {
  if (f.kind === "videos") return `Add ${plural(f.videos, "episode")}`;
  if (f.left === 0) return "Nothing new to add";
  return f.hub && f.need_mb > 0 ? `Download ${megabytes(f.need_mb)} and add ${plural(f.count, "episode")}` : `Add ${plural(f.count, "episode")}`;
}
