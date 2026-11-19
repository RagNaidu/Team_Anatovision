// Words for the publishing window (GET /api/meta -> publish_window). Pure: unit-tested.
export interface WindowInfo { window: string; tz: string; open: boolean }

const TZ_SHORT: Record<string, string> = { "America/New_York": "ET", "America/Chicago": "CT", "America/Denver": "MT", "America/Los_Angeles": "PT", UTC: "UTC" };

export function tzShort(tz: string): string {
  if (TZ_SHORT[tz]) return TZ_SHORT[tz];
  try {
    return new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "short" }).formatToParts(new Date()).find((p) => p.type === "timeZoneName")?.value ?? tz;
  } catch { return tz; }
}

/** "Publishing is allowed 18:00-07:00 ET" (with "Closed right now." when it is outside the window). null when no window is set. */
export function windowLabel(w: WindowInfo | null | undefined): string | null {
  if (!w || !w.window) return null;
  const ranges = w.window.split(",").map((r) => r.trim()).filter(Boolean).join(", ");
  return `Publishing is allowed ${ranges}${w.tz ? ` ${tzShort(w.tz)}` : ""}.${w.open ? "" : " It is closed right now."}`;
}

export const OVERRIDE_WARNING = "Students may briefly see unapproved text while the index is rebuilt. Only do this when no one is in the lab.";
