// What the student reads for each grade of the second-model check. Words AND an icon name, never colour alone. "off" = no badge.
export type Grade = "checked" | "not_supported" | "unverified" | "off";
export interface GradeInfo { label: string; icon: "check" | "warn" | "unknown"; warning: boolean }

/** What the answer was built from: the course notes (also guides and verified fixes), the OpenStax reference text only, or the web (Wikipedia / NLM). */
export type GradeBasis = "notes" | "reference" | "web";

const LABELS: Record<GradeBasis, Record<Exclude<Grade, "off">, string>> = {
  notes: { checked: "Checked against course notes", not_supported: "Couldn't fully confirm this from the notes. Check the cited pages.", unverified: "Not verified. Check the notes." },
  reference: { checked: "Checked against the reference text", not_supported: "Couldn't fully confirm this from the reference text. Check the cited sections.", unverified: "Not verified. Check the reference text." },
  web: { checked: "Checked against the cited source", not_supported: "Couldn't fully confirm this from the cited source. Check the link.", unverified: "Not verified. Check the cited source." },
};
const ICON: Record<Exclude<Grade, "off">, GradeInfo["icon"]> = { checked: "check", not_supported: "warn", unverified: "unknown" };

/** The basis of an answer from the types of its sources, the same rule as the server: any notes / guide / verified fix = notes, else any web = web, else OpenStax only = reference.
 *  Used when the message carries no `grade_basis` (an answer saved before it existed). */
export function basisOf(sources: { type: string }[] | null | undefined): GradeBasis {
  const t = new Set((sources ?? []).map((s) => s.type));
  if (t.has("notes") || t.has("guide") || t.has("verified_fix")) return "notes";
  if (t.has("wikipedia") || t.has("web")) return "web";
  return t.has("openstax") ? "reference" : "notes";
}

/** The badge for a grade and the basis of the answer, or null (grade "off", missing, or anything this version does not know). Course-notes wording only when the notes were a source. */
export function gradeInfo(grade: string | null | undefined, basis: GradeBasis = "notes"): GradeInfo | null {
  if (grade !== "checked" && grade !== "not_supported" && grade !== "unverified") return null;
  const b: GradeBasis = basis === "reference" || basis === "web" ? basis : "notes";
  return { label: LABELS[b][grade], icon: ICON[grade], warning: grade !== "checked" };
}
