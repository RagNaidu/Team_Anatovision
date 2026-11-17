/** GET /api/meta → {"ask_status": true, "version": "...", "grader_mode": "off|label|block"}: what the backend offers. No secrets; read once. Anything else means "not offered". */
export type GraderMode = "off" | "label" | "block";
export interface Meta { ask_status: boolean; version: string; grader_mode: GraderMode }

export function parseMeta(json: unknown): Meta | null {
  if (!json || typeof json !== "object") return null;
  const j = json as Record<string, unknown>;
  if (typeof j.ask_status !== "boolean") return null;
  const mode = j.grader_mode === "label" || j.grader_mode === "block" ? j.grader_mode : "off";      // an older backend has no grader
  return { ask_status: j.ask_status, version: typeof j.version === "string" ? j.version : "", grader_mode: mode };
}

export function askStatusOffered(json: unknown): boolean {
  return parseMeta(json)?.ask_status === true;
}
