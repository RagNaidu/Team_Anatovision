import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Wordmark } from "@/components/Wordmark";
import { ATTRIBUTION_LINE, LegalLinks } from "@/components/LegalLinks";
import { useAuth } from "@/state/auth";

/** A standalone page (Privacy, Credits): reachable without signing in, with a way back. */
export function InfoPage({ title, intro, children }: { title: string; intro?: string; children: ReactNode }) {
  const { user } = useAuth();
  return (
    <div className="min-h-dvh bg-bone">
      <header className="border-b border-line px-6 py-4 max-sm:px-4">
        <div className="mx-auto flex max-w-[760px] items-center justify-between gap-4">
          <Link to="/" aria-label="AnatoVision home"><Wordmark size={26} /></Link>
          <Link to={user ? "/" : "/login"} className="text-[14px] text-accent underline underline-offset-2">{user ? "Back to the app" : "Back to sign in"}</Link>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="focus:outline-none mx-auto max-w-[760px] px-6 py-10 max-sm:px-4">
        <h1 className="font-serif text-[30px] font-semibold text-ink max-sm:text-[26px]">{title}</h1>
        {intro && <p className="mt-2 text-[15px] text-body-2">{intro}</p>}
        <div className="mt-6 space-y-8">{children}</div>
      </main>
      <footer className="border-t border-line px-6 py-5 max-sm:px-4"><div className="mx-auto max-w-[760px]"><LegalLinks /><p className="mt-2 text-[12px] text-muted">{ATTRIBUTION_LINE}</p></div></footer>
    </div>
  );
}
