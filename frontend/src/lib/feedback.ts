// Thumbs on an answer: pressing the chosen thumb again takes it back. Pure: unit-tested.
export type Thumb = "up" | "down" | null;
export type ThumbValue = "up" | "down" | "none";

export function nextThumb(current: Thumb, pressed: "up" | "down"): Thumb {
  return current === pressed ? null : pressed;
}
/** What POST /api/messages/{id}/feedback is sent: the thumb, or "none" to remove it. */
export function thumbValue(t: Thumb): ThumbValue {
  return t ?? "none";
}
export function thanksFor(t: Thumb): string {
  return t ? "Thanks for the feedback." : "";
}
