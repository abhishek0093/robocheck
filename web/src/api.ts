import type { Applied, Edit, Found, LabelPage, LabelsBy, Opened, OverviewData, ReviewFile, RunState, Snapshot, VideoItem } from "./types";

export class ApiError extends Error {
  constructor(public status: number, public detail: unknown) {
    super(typeof detail === "string" ? detail : ((detail as { message?: string })?.message ?? `HTTP ${status}`));
  }
}

let signedOut: () => void = () => {};

/** Any 401 sends the reviewer back to sign-in; unsaved edits are lost (accepted shortcut, eng D6). */
export function onSignedOut(handler: () => void) {
  signedOut = handler;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Server not responding");
  }
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (res.status === 401 && path !== "/api/login") {
    signedOut();
    throw new ApiError(401, "Sign in again");
  }
  if (!res.ok) throw new ApiError(res.status, data?.detail ?? `Server error ${res.status}`);
  return data as T;
}

export const api = {
  login: (username: string, password: string) => request<{ username: string }>("POST", "/api/login", { username, password }),
  logout: () => request<null>("POST", "/api/logout"),
  me: () => request<{ username: string | null; demo: number | null }>("GET", "/api/me"),
  videos: () => request<VideoItem[]>("GET", "/api/videos"),
  open: (id: string, draft?: string) => request<Opened>("GET",
    `/api/videos/${encodeURIComponent(id)}${draft ? `?draft=${encodeURIComponent(draft)}` : ""}`),
  apply: (doc: ReviewFile, edit: Edit) =>
    request<Applied>("POST", `/api/videos/${encodeURIComponent(doc.video.video_id)}/apply`, { doc, edit }),
  save: (doc: ReviewFile, baseRevision: number, overwrite = false) =>
    request<Snapshot>("PUT", `/api/videos/${encodeURIComponent(doc.video.video_id)}`, {
      doc, base_revision: baseRevision, overwrite,
    }),
  overview: (key: string) => request<OverviewData>("GET", `/api/tasks/${encodeURIComponent(key)}`),
  run: () => request<RunState | null>("GET", "/api/run"),
  startRun: (key: string) => request<RunState | null>("POST", "/api/run", { key }),
  stopRun: (key: string) => request<RunState | null>("POST", "/api/run/stop", { key }),
  useModel: (key: string, number: number) => request<RunState | null>("POST", `/api/tasks/${encodeURIComponent(key)}/use`, { number }),
  labelPage: (key: string) => request<LabelPage>("GET", `/api/tasks/${encodeURIComponent(key)}/label`),
  saveGuide: (key: string, text: string) => request<LabelPage>("PUT", `/api/tasks/${encodeURIComponent(key)}/guide`, { text }),
  startLabel: (key: string, episodes: number[]) => request<RunState | null>("POST", `/api/tasks/${encodeURIComponent(key)}/label`, { episodes }),
  prepareHandoff: (key: string, episodes: number[]) => request<LabelPage>("POST", `/api/tasks/${encodeURIComponent(key)}/handoff`, { episodes }),
  writeDataset: (key: string) => request<RunState | null>("POST", "/api/write", { key }),
  look: (what: { source: string; camera?: string; task?: string; count?: number; find?: string }) => request<Found>("POST", "/api/new/look", what),
  addData: (what: { how: string; source: string; name: string; task: string; camera?: string; count?: number; labels_by?: LabelsBy }) =>
    request<RunState | null>("POST", "/api/new/add", what),
  saveClaudeKey: (apiKey: string) => request<null>("PUT", "/api/claude-key", { api_key: apiKey }),
  removeClaudeKey: () => request<null>("DELETE", "/api/claude-key"),
  videoUrl: (id: string) => `/api/videos/${encodeURIComponent(id)}/video`,
};
