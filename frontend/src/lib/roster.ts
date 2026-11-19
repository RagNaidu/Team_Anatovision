// Pure helpers for the class-list import and the one-time temporary passwords. No React, no fetch: unit-tested.
export interface PreviewRow { row: number; username: string; name: string; lectures: string[]; problems: string[] }
export interface Preview { import_id: string; total: number; valid: number; invalid: number; rows: PreviewRow[] }

/** Confirm is allowed only when there is at least one row and every row is fine (the server refuses a list with a problem as well). */
export function canConfirm(p: Preview | null): boolean {
  return !!p && p.total > 0 && p.invalid === 0 && p.rows.every((r) => r.problems.length === 0);
}

export const TEMPLATE_CSV = "username,name,lectures\nexample.student,Example Student,lecture-08;lecture-09\n";
export const PASSWORD_FILE_WARNING = "Save this file now. These passwords are shown only once.";

/** The file name of the one-time download. */
export function passwordFileName(now = new Date()): string {
  return `temporary-passwords-${now.toISOString().slice(0, 10)}.csv`;
}

/**
 * Holds the text of a one-time download OUTSIDE React (no state, no storage, no log) until it is handed to the browser. `take()` returns it once and forgets it;
 * `drop()` forgets it without a download (the person left the page). `pending` says whether there is still something to offer.
 */
export class OneTimeFile {
  #text: string | null = null;
  set(text: string): void { this.#text = text; }
  get pending(): boolean { return this.#text !== null; }
  take(): string | null { const t = this.#text; this.#text = null; return t; }
  drop(): void { this.#text = null; }
}

/** Number of passwords in a `username,temporary_password` CSV (the header line is not counted). Never returns the passwords themselves. */
export function countPasswords(csv: string): number {
  return Math.max(0, csv.split(/\r?\n/).filter((l) => l.trim()).length - 1);
}
