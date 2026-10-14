// Undo history for one video (design D7): every applied change is a snapshot; undo and redo move
// through them locally, with no server call, because each snapshot was already checked by the server.
// It also counts unsaved changes as the distance from the last saved snapshot (design D4).

export interface Entry<T> {
  value: T;
  label: string;
  focus?: string | null; // the segment the change acted on, reselected after undo or redo
}

export class History<T> {
  private entries: Entry<T>[];
  private index = 0;
  private savedIndex: number | null = 0;

  constructor(initial: T) {
    this.entries = [{ value: initial, label: "opened" }];
  }

  get current(): T {
    return this.entries[this.index].value;
  }

  /** The current entry itself: a save remembers it, since its index can be reused by a later change. */
  get currentEntry(): Entry<T> {
    return this.entries[this.index];
  }

  get canUndo(): boolean {
    return this.index > 0;
  }

  get canRedo(): boolean {
    return this.index < this.entries.length - 1;
  }

  get unsaved(): number {
    if (this.savedIndex === null) return Math.max(1, this.index);
    return Math.abs(this.index - this.savedIndex);
  }

  push(value: T, label: string, focus: string | null = null): void {
    this.entries = this.entries.slice(0, this.index + 1);
    if (this.savedIndex !== null && this.savedIndex > this.index) this.savedIndex = null;
    this.entries.push({ value, label, focus });
    this.index += 1;
  }

  /** Returns the change that was undone (its label and the segment it acted on), or null. */
  undo(): Entry<T> | null {
    if (!this.canUndo) return null;
    const entry = this.entries[this.index];
    this.index -= 1;
    return entry;
  }

  redo(): Entry<T> | null {
    if (!this.canRedo) return null;
    this.index += 1;
    return this.entries[this.index];
  }

  /** After a save, the saved value replaces the entry that was saved (it carries the new revision). Changes made
   *  while the save was in flight stay as they are; if undo and a new change cut that entry off, no entry matches
   *  the file any more. */
  markSaved(saved: T, entry: Entry<T> = this.currentEntry): void {
    const at = this.entries.indexOf(entry);
    if (at < 0) {
      this.savedIndex = null;
      return;
    }
    this.entries[at] = { ...entry, value: saved };
    this.savedIndex = at;
  }
}
