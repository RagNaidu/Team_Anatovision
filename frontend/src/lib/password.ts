// The rules the forced password-change screen checks BEFORE it calls the server (the server checks them again and has the last word; it also refuses a new password equal to the temporary one).
export const MIN_PASSWORD = 10;

export function passwordProblem(next: string, confirm: string, username = ""): string | null {
  if (next.length < MIN_PASSWORD) return `The new password needs at least ${MIN_PASSWORD} characters.`;
  if (username && next.toLowerCase() === username.toLowerCase()) return "The new password can't be your username.";
  if (next !== confirm) return "The two new passwords don't match.";
  return null;
}

/** After POST /auth/change-password: where the screen goes. A 401 means the server ended this session too (politely: back to sign-in). */
export function afterChange(status: number | null): "continue" | "sign_in" | "stay" {
  return status === null ? "continue" : status === 401 ? "sign_in" : "stay";
}
