/** GET /api/meta → {"ask_status": true, "version": "...", "grader_mode": "off|label|block"}: what the backend offers. No secrets; read once. Anything else means "not offered". */
export type GraderMode = "off" | "label" | "block";
export interface PublishWindowInfo { window: string; tz: string; open: boolean }
export interface Meta { ask_status: boolean; version: string; grader_mode: GraderMode; publish_window: PublishWindowInfo | null }

export function parseMeta(json: unknown): Meta | null {
  if (!json || typeof json !== "object") return null;
  const j = json as Record<string, unknown>;
  if (typeof j.ask_status !== "boolean") return null;
  const mode = j.grader_mode === "label" || j.grader_mode === "block" ? j.grader_mode : "off";      // an older backend has no grader
  const w = j.publish_window as Record<string, unknown> | null | undefined;
  const window: PublishWindowInfo | null = w && typeof w === "object" && typeof w.window === "string" ? { window: w.window, tz: typeof w.tz === "string" ? w.tz : "", open: w.open !== false } : null;
  return { ask_status: j.ask_status, version: typeof j.version === "string" ? j.version : "", grader_mode: mode, publish_window: window };
}

export function askStatusOffered(json: unknown): boolean {
  return parseMeta(json)?.ask_status === true;
}
