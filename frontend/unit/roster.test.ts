import test from "node:test";
import assert from "node:assert/strict";
import { OneTimeFile, PASSWORD_FILE_WARNING, TEMPLATE_CSV, canConfirm, countPasswords, passwordFileName, type Preview } from "../src/lib/roster.ts";

const row = (n: number, problems: string[] = []) => ({ row: n, username: `s${n}`, name: "", lectures: [], problems });
const preview = (rows: ReturnType<typeof row>[]): Preview => ({ import_id: "i1", total: rows.length, valid: rows.filter((r) => !r.problems.length).length, invalid: rows.filter((r) => r.problems.length).length, rows });

test("confirm needs at least one row and no problem rows", () => {
  assert.equal(canConfirm(null), false);
  assert.equal(canConfirm(preview([])), false);
  assert.equal(canConfirm(preview([row(2), row(3)])), true);
  assert.equal(canConfirm(preview([row(2), row(3, ["The username is empty."])])), false);
});

test("the passwords can be taken exactly once and are forgotten afterwards", () => {
  const f = new OneTimeFile();
  assert.equal(f.pending, false); assert.equal(f.take(), null);
  f.set("username,temporary_password\ns2,Abc-123-xyz\n");
  assert.equal(f.pending, true);
  assert.match(f.take() ?? "", /Abc-123-xyz/);
  assert.equal(f.pending, false); assert.equal(f.take(), null);          // a second download is impossible
});

test("leaving the page drops the passwords without a download", () => {
  const f = new OneTimeFile(); f.set("secret"); f.drop();
  assert.equal(f.pending, false); assert.equal(f.take(), null);
});

test("passwords are counted, never returned", () => {
  assert.equal(countPasswords("username,temporary_password\na,1\nb,2\n"), 2);
  assert.equal(countPasswords("username,temporary_password\n"), 0);
  assert.equal(countPasswords(""), 0);
});

test("the warning, the file name and the template are as specified", () => {
  assert.equal(PASSWORD_FILE_WARNING, "Save this file now. These passwords are shown only once.");
  assert.equal(passwordFileName(new Date("2026-11-20T10:00:00Z")), "temporary-passwords-2026-11-20.csv");
  assert.match(TEMPLATE_CSV, /^username,name,lectures\n/);
});
