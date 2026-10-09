// Edits go to the server one at a time, each on the document the previous one returned (eng D2).
// A blocked edit (422) is reported and skipped. Any other failure stops the queue: the failed edit is
// kept for Retry, edits queued behind it are dropped, earlier edits stay applied (eng D14).
import type { Edit, ReviewFile, Snapshot } from "./types";

export interface QueueError {
  status: number;
  message: string;
}

export interface QueueHooks {
  apply: (doc: ReviewFile, edit: Edit) => Promise<Snapshot>;
  current: () => ReviewFile;
  applied: (snap: Snapshot, edit: Edit) => void;
  blocked: (message: string, edit: Edit) => void;
  failed: (message: string, edit: Edit, dropped: number) => void;
  signedOut: () => void;
}

export class EditQueue {
  private pending: Edit[] = [];
  private running = false;
  private failedEdit: Edit | null = null;

  constructor(private hooks: QueueHooks) {}

  /** False while stopped on a failure: the caller shows the banner instead of queueing. */
  push(edit: Edit): boolean {
    if (this.failedEdit) return false;
    this.pending.push(edit);
    void this.run();
    return true;
  }

  get stopped(): boolean {
    return this.failedEdit !== null;
  }

  get busy(): boolean {
    return this.running || this.pending.length > 0;
  }

  retry(): void {
    if (!this.failedEdit) return;
    this.pending.unshift(this.failedEdit);
    this.failedEdit = null;
    void this.run();
  }

  /** Forget everything, for example when the reviewer switches video or undoes. */
  clear(): void {
    this.pending = [];
    this.failedEdit = null;
  }

  private async run(): Promise<void> {
    if (this.running) return;
    this.running = true;
    try {
      while (this.pending.length > 0 && !this.failedEdit) {
        const edit = this.pending.shift()!;
        try {
          const snap = await this.hooks.apply(this.hooks.current(), edit);
          this.hooks.applied(snap, edit);
        } catch (err) {
          const e = err as QueueError;
          if (e.status === 422) {
            this.hooks.blocked(e.message, edit);
          } else if (e.status === 401) {
            this.pending = [];
            this.hooks.signedOut();
          } else {
            const dropped = this.pending.length;
            this.pending = [];
            this.failedEdit = edit;
            this.hooks.failed(e.message, edit, dropped);
          }
        }
      }
    } finally {
      this.running = false;
    }
  }
}
