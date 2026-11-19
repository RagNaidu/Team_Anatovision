import test from "node:test";
import assert from "node:assert/strict";
import { DEFAULT_CONTACT, contactFrom, daysPhrase, markNoticeSeen, noticeKey, noticePoints, noticeSeen, privacySections, shouldShowNotice, type PrivacyMeta, type StorageLike } from "../src/lib/privacy.ts";

const meta = (over: Partial<PrivacyMeta> = {}): PrivacyMeta => ({ chat_retention_days: 90, question_log_retention_days: 45, web_fallback: false, voice_note: "Browser speech.", ...over });
const mem = (): StorageLike & { data: Map<string, string> } => { const data = new Map<string, string>(); return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => void data.set(k, v) }; };
const text = (s: ReturnType<typeof privacySections>) => s.flatMap((x) => x.body).join("\n");

test("retention days come from /api/meta, never from the text itself", () => {
  assert.match(text(privacySections(meta({ chat_retention_days: 30, question_log_retention_days: 7 }), "x")), /chat history is kept for 30 days.*kept for 7 days/i);
  assert.match(text(privacySections(meta({ chat_retention_days: 1 }), "x")), /for 1 day after/);
  assert.match(noticePoints(meta({ chat_retention_days: 12, question_log_retention_days: 34 })).join(" "), /12 days.*34 days/);
});

test("with no number from the server the text says a limited time, never a made-up figure", () => {
  assert.equal(daysPhrase(null), "a limited time"); assert.equal(daysPhrase(0), "a limited time"); assert.equal(daysPhrase(NaN), "a limited time");
  const t = text(privacySections(null, "x"));
  assert.match(t, /a limited time/); assert.doesNotMatch(t, /\b\d+ days?\b/);
});

test("the plain-English facts are all there", () => {
  const t = text(privacySections(meta(), "Dr. Inglis"));
  for (const need of [/questions and the answers/i, /thumbs/i, /reports?/i, /instructors can see/i, /BullsAI/, /personal or health information/i, /Ask Dr\. Inglis\./]) assert.match(t, need);
  assert.match(text(privacySections(meta({ voice_note: "Browser speech." }), "x")), /Browser speech\./);
});

test("Wikipedia is mentioned only when the web fallback is on", () => {
  assert.doesNotMatch(text(privacySections(meta({ web_fallback: false }), "x")), /Wikipedia/);
  assert.match(text(privacySections(meta({ web_fallback: true }), "x")), /Wikipedia/);
});

test("the contact comes from VITE_PRIVACY_CONTACT, default your course instructor", () => {
  assert.equal(contactFrom(undefined), DEFAULT_CONTACT); assert.equal(contactFrom("  "), "your course instructor"); assert.equal(contactFrom(" Dr. A, a@b.edu "), "Dr. A, a@b.edu");
  assert.match(text(privacySections(meta(), DEFAULT_CONTACT)), /Ask your course instructor\./);
});

test("the first-use notice is shown once per user and remembered", () => {
  const s = mem();
  assert.equal(shouldShowNotice(s, "student1"), true);
  markNoticeSeen(s, "student1");
  assert.equal(s.data.get(noticeKey("student1")), "1");
  assert.equal(shouldShowNotice(s, "student1"), false);
  assert.equal(shouldShowNotice(s, "student2"), true);               // another user on the same browser still sees it
  assert.equal(shouldShowNotice(s, null), false);                    // nobody signed in: nothing to show
});

test("blocked storage never throws: the notice simply shows again", () => {
  const broken: StorageLike = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
  assert.equal(noticeSeen(broken, "u"), false); assert.doesNotThrow(() => markNoticeSeen(broken, "u")); assert.equal(shouldShowNotice(broken, "u"), true);
  assert.equal(noticeSeen(null, "u"), false); assert.doesNotThrow(() => markNoticeSeen(undefined, "u"));
});
