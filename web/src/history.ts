// Undo history for one video (design D7): every applied change is a snapshot; undo and redo move
// through them locally, with no server call, because each snapshot was already checked by the server.
// It also counts unsaved changes as the distance from the last saved snapshot (design D4).

export interface Entry<T> {
  value: T;
  label: string;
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

  push(value: T, label: string): void {
    this.entries = this.entries.slice(0, this.index + 1);
    if (this.savedIndex !== null && this.savedIndex > this.index) this.savedIndex = null;
    this.entries.push({ value, label });
    this.index += 1;
  }

  /** Returns the label of the change that was undone, or null. */
  undo(): string | null {
    if (!this.canUndo) return null;
    const label = this.entries[this.index].label;
    this.index -= 1;
    return label;
  }

  redo(): string | null {
    if (!this.canRedo) return null;
    this.index += 1;
    return this.entries[this.index].label;
  }

  /** After a save, the saved value replaces the current entry (it carries the new revision). */
  markSaved(saved: T): void {
    this.entries[this.index] = { ...this.entries[this.index], value: saved };
    this.savedIndex = this.index;
  }
}
