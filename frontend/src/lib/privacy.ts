// The privacy text, the first-use notice and its memory. Pure (no React, no fetch): unit-tested. The wording is a DRAFT until UBIT and Dr. Inglis approve it
// (see docs/PRIVACY_NOTICE_DRAFT.md); the UI itself does not say so.
export interface PrivacyMeta { chat_retention_days: number | null; question_log_retention_days: number | null; web_fallback: boolean; voice_note: string }
export interface PrivacySection { id: string; title: string; body: string[] }

export const DEFAULT_CONTACT = "your course instructor";

/** VITE_PRIVACY_CONTACT, else "your course instructor". */
export function contactFrom(value: string | undefined | null): string {
  const v = (value ?? "").trim();
  return v || DEFAULT_CONTACT;
}

/** "90 days" / "1 day"; with no number from the server: "a limited time" (never a made-up figure). */
export function daysPhrase(days: number | null | undefined): string {
  if (typeof days !== "number" || !Number.isFinite(days) || days <= 0) return "a limited time";
  const d = Math.round(days);
  return `${d} day${d === 1 ? "" : "s"}`;
}

export function privacySections(meta: PrivacyMeta | null, contact: string): PrivacySection[] {
  const chat = daysPhrase(meta?.chat_retention_days);
  const log = daysPhrase(meta?.question_log_retention_days);
  const web = meta?.web_fallback === true;
  return [
    { id: "stored", title: "What is stored", body: [
      "Your questions and the answers you get, your thumbs up or down, and any mistake report you send (with the comment you write).",
      "Your quiz attempts and Guide progress, and which lectures and guides you may open.",
    ] },
    { id: "who", title: "Who can see it", body: [
      "Your instructors can see your questions, the answers, your thumbs and your reports, so they can check the answers and improve the notes. Other students cannot.",
    ] },
    { id: "ai", title: "Where your questions go", body: [
      "Your question, and the passages of the course notes needed to answer it, are sent to the university's AI service (BullsAI) to write the answer and to check it.",
      ...(web ? ["If the course notes do not cover a question, a few keywords from it may be sent to Wikipedia to look it up."] : []),
      "Do not type personal or health information into the assistant: not your own, not anyone else's.",
    ] },
    { id: "kept", title: "How long it is kept", body: [
      `Your chat history is kept for ${chat} after the last message in a chat, then deleted. The instructors' log of questions is kept for ${log}.`,
      "You can delete a chat yourself at any time.",
    ] },
    { id: "voice", title: "Voice input", body: [
      "Voice input is off unless you turn it on. It only works when your browser can recognise speech on your own device. No audio is ever sent to AnatoVision.",
      ...(meta?.voice_note ? [meta.voice_note] : []),
    ] },
    { id: "contact", title: "Questions about this", body: [`Ask ${contact}.`] },
  ];
}

/** The short first-use notice: the same facts in five lines. */
export function noticePoints(meta: PrivacyMeta | null): string[] {
  return [
    "Your questions, the answers, your thumbs and your reports are stored, and your instructors can see them.",
    "Questions are sent to the university's AI service (BullsAI) to write and check answers.",
    "Do not enter personal or health information.",
    `Chat history is kept for ${daysPhrase(meta?.chat_retention_days)}; the instructors' question log for ${daysPhrase(meta?.question_log_retention_days)}.`,
  ];
}

// ---- remembering that the notice was seen (this browser only; storage can be blocked, so nothing here may throw)
export interface StorageLike { getItem(k: string): string | null; setItem(k: string, v: string): void }
export const noticeKey = (userId: string) => `av_privacy_seen_${userId}`;

export function noticeSeen(storage: StorageLike | null | undefined, userId: string): boolean {
  try { return storage?.getItem(noticeKey(userId)) === "1"; } catch { return false; }
}
export function markNoticeSeen(storage: StorageLike | null | undefined, userId: string): void {
  try { storage?.setItem(noticeKey(userId), "1"); } catch { /* private window: the notice shows again next time, which is harmless */ }
}
/** Show the notice when there is a signed-in user who has not seen it yet. */
export function shouldShowNotice(storage: StorageLike | null | undefined, userId: string | null | undefined): boolean {
  return !!userId && !noticeSeen(storage, userId);
}
