// What the student reads for each grade of the second-model check. Words AND an icon name, never colour alone. "off" = no badge.
export type Grade = "checked" | "not_supported" | "unverified" | "off";
export interface GradeInfo { label: string; icon: "check" | "warn" | "unknown"; warning: boolean }

export const GRADE_INFO: Record<Exclude<Grade, "off">, GradeInfo> = {
  checked: { label: "Checked against course notes", icon: "check", warning: false },
  not_supported: { label: "Couldn't fully confirm this from the notes. Check the cited pages.", icon: "warn", warning: true },
  unverified: { label: "Not verified. Check the notes.", icon: "unknown", warning: true },
};

/** The badge for a grade, or null (grade "off", missing, or anything this version does not know). */
export function gradeInfo(grade: string | null | undefined): GradeInfo | null {
  return grade === "checked" || grade === "not_supported" || grade === "unverified" ? GRADE_INFO[grade] : null;
}
