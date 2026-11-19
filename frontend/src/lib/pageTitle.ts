// The document title of each screen (WCAG 2.4.2). Pure: unit-tested. The app name goes last: "Ask - AnatoVision".
export const APP = "AnatoVision";

const EXACT: Record<string, string> = {
  "/login": "Sign in", "/privacy": "Privacy", "/credits": "Credits", "/ask": "Ask", "/guide": "Guide", "/quiz": "Quiz",
  "/admin": "Overview", "/admin/review": "Review queue", "/admin/notes": "Notes", "/admin/bank": "Question bank", "/admin/questions": "Student questions",
  "/admin/web-quizzes": "Web quizzes", "/admin/access": "Access", "/admin/access/import": "Import students", "/admin/preview": "Preview as student",
};
const PREFIX: [string, string][] = [["/ask/", "Ask"], ["/guide/", "Guide"], ["/quiz/", "Quiz"], ["/admin/notes/", "Notes"], ["/admin/bank/", "Question bank"]];

export function titleFor(pathname: string, mustChangePassword = false): string {
  if (mustChangePassword) return `Choose a new password - ${APP}`;
  const p = pathname.replace(/\/+$/, "") || "/";
  const name = EXACT[p] ?? PREFIX.find(([pre]) => p.startsWith(pre))?.[1] ?? "";
  return name ? `${name} - ${APP}` : APP;
}
