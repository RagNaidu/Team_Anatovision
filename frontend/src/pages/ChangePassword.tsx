import { useState, type FormEvent } from "react";
import { Eye, EyeOff } from "lucide-react";
import { Wordmark } from "@/components/Wordmark";
import { LegalLinks } from "@/components/LegalLinks";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/state/auth";
import { api, ApiError, errorMessage } from "@/lib/api";
import { MIN_PASSWORD, afterChange, passwordProblem } from "@/lib/password";

/** Full-page screen for an account with a temporary password (a new student, or after a reset): nothing else is reachable until it is done. */
export default function ChangePassword() {
  const { user, passwordChanged, signOut } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const problem = passwordProblem(current, next, confirm, user?.id);
    if (problem) { setError(problem); return; }
    setBusy(true); setError(null);
    try {
      await api.changePassword(current, next);
      passwordChanged();
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      if (afterChange(status) === "sign_in") await signOut();       // the server ended the session as well: back to sign-in
      else setError(errorMessage(err, "Couldn't change the password. Please try again."));
    } finally { setBusy(false); }
  }
  const field = (id: string, label: string, value: string, set: (v: string) => void, auto: string, hint?: string) => (
    <div>
      <label htmlFor={id} className="mb-1 block text-[14px] text-body-2">{label}</label>
      <input id={id} type={show ? "text" : "password"} autoComplete={auto} value={value} onChange={(e) => set(e.target.value)}
        className="h-11 w-full rounded-lg border border-line-strong bg-bone px-3 text-[15px]" />
      {hint && <p className="mt-1 text-[12px] text-muted">{hint}</p>}
    </div>
  );
  return (
    <main id="main" tabIndex={-1} className="flex min-h-dvh flex-col items-center justify-center bg-bone px-4 py-10 focus:outline-none" data-testid="change-password">
      <div className="w-full max-w-[420px] rounded-xl border border-line bg-surface p-8 shadow-soft">
        <h1 className="m-0"><Wordmark size={34} /></h1>
        <h2 className="mt-5 font-serif text-[22px] font-semibold text-ink">Choose a new password</h2>
        <p className="mt-1 text-[14px] text-body-2">You signed in with a temporary password. Choose your own to continue.</p>
        <form onSubmit={submit} className="mt-6 space-y-4" noValidate>
          {field("current-password", "Current (temporary) password", current, setCurrent, "current-password")}
          {field("new-password", "New password", next, setNext, "new-password", `At least ${MIN_PASSWORD} characters.`)}
          {field("confirm-password", "Confirm new password", confirm, setConfirm, "new-password")}
          <label className="flex items-center gap-2 text-[13px] text-muted">
            <button type="button" onClick={() => setShow((v) => !v)} aria-pressed={show} aria-label={show ? "Hide passwords" : "Show passwords"}
              className="inline-flex h-7 w-7 items-center justify-center rounded-md hover:bg-surface-2">{show ? <EyeOff size={16} strokeWidth={1.5} aria-hidden /> : <Eye size={16} strokeWidth={1.5} aria-hidden />}</button>
            {show ? "Passwords are shown" : "Passwords are hidden"}
          </label>
          <div aria-live="polite" className="min-h-[20px] text-[14px]">{error && <p role="alert" className="text-accent">{error}</p>}</div>
          <Button type="submit" size="lg" className="w-full" disabled={busy}>{busy ? "Saving…" : "Save and continue"}</Button>
          <button type="button" onClick={() => void signOut()} className="w-full text-center text-[13px] text-muted underline underline-offset-2">Sign out instead</button>
        </form>
      </div>
      <LegalLinks className="mt-6 justify-center" />
    </main>
  );
}
