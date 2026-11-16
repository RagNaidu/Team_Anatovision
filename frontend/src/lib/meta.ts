/** GET /api/meta → {"ask_status": true, "version": "..."}: what the backend offers. No secrets; read once. Anything else means "not offered". */
export interface Meta { ask_status: boolean; version: string }

export function parseMeta(json: unknown): Meta | null {
  if (!json || typeof json !== "object") return null;
  const j = json as Record<string, unknown>;
  if (typeof j.ask_status !== "boolean") return null;
  return { ask_status: j.ask_status, version: typeof j.version === "string" ? j.version : "" };
}

export function askStatusOffered(json: unknown): boolean {
  return parseMeta(json)?.ask_status === true;
}
