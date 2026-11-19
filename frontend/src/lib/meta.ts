/** GET /api/meta → {"ask_status": true, "version": "...", "grader_mode": "off|label|block"}: what the backend offers. No secrets; read once. Anything else means "not offered". */
export type GraderMode = "off" | "label" | "block";
export interface PublishWindowInfo { window: string; tz: string; open: boolean }
export interface Meta {
  ask_status: boolean; version: string; grader_mode: GraderMode; publish_window: PublishWindowInfo | null;
  /** public settings (additive; an older backend has none, so these have safe defaults) */
  chat_retention_days: number | null; question_log_retention_days: number | null; web_fallback: boolean; voice_note: string;
}

export function parseMeta(json: unknown): Meta | null {
  if (!json || typeof json !== "object") return null;
  const j = json as Record<string, unknown>;
  if (typeof j.ask_status !== "boolean") return null;
  const mode = j.grader_mode === "label" || j.grader_mode === "block" ? j.grader_mode : "off";      // an older backend has no grader
  const w = j.publish_window as Record<string, unknown> | null | undefined;
  const window: PublishWindowInfo | null = w && typeof w === "object" && typeof w.window === "string" ? { window: w.window, tz: typeof w.tz === "string" ? w.tz : "", open: w.open !== false } : null;
  const days = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null);
  return {
    ask_status: j.ask_status, version: typeof j.version === "string" ? j.version : "", grader_mode: mode, publish_window: window,
    chat_retention_days: days(j.chat_retention_days), question_log_retention_days: days(j.question_log_retention_days),
    web_fallback: j.web_fallback === true, voice_note: typeof j.voice_note === "string" ? j.voice_note : "",
  };
}

export function askStatusOffered(json: unknown): boolean {
  return parseMeta(json)?.ask_status === true;
}
