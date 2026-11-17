/** The text to show for an error body. A coded error ({"error": "busy", "message": "Lots of students ..."}: busy, quota, rate_limited, daily_limit) carries its words in
 *  `message`; an older error body is {"error": "<the words>"}. */
export function messageFromBody(data: unknown): string {
  if (!data || typeof data !== "object") return "";
  const d = data as Record<string, unknown>;
  if (typeof d.message === "string" && d.message) return d.message;
  return typeof d.error === "string" ? d.error : "";
}
