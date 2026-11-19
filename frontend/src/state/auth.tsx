import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import type { Preview, User } from "@/lib/types";
import { store } from "@/lib/utils";

// The session cookie is httpOnly, so the page cannot see it. This hint says "this browser signed in before", so a first visit
// goes straight to the login page without a pointless GET /api/auth/me that would answer 401 (and show up as a console error).
const HINT = "av_signed_in";

interface AuthValue {
  status: "loading" | "in" | "out";
  user: User | null;
  preview: Preview | null;
  notice: string | null;
  signIn: (username: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  refresh: () => Promise<void>;
  clearNotice: () => void;
  /** the account has a temporary password (from /auth/me, the login, or any call answering 403 password_change_required) */
  mustChange: boolean;
  passwordChanged: () => void;
}
const Ctx = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthValue["status"]>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [forced, setForced] = useState(false);

  const refresh = useCallback(async () => {
    if (!store.get<boolean>(HINT, false)) { setUser(null); setPreview(null); setStatus("out"); return; }
    try {
      const me = await api.me();
      setUser(me.user);
      setPreview(me.preview ?? null);
      setStatus("in");
    } catch {
      store.remove(HINT);
      setUser(null);
      setPreview(null);
      setStatus("out");
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    const on = () => {
      store.remove(HINT);
      setUser(null);
      setPreview(null);
      setStatus("out");
      setNotice("Your session ended. Please sign in again.");
    };
    const force = () => setForced(true);
    window.addEventListener("av:unauthorized", on);
    window.addEventListener("av:password-change", force);
    return () => { window.removeEventListener("av:unauthorized", on); window.removeEventListener("av:password-change", force); };
  }, []);

  const signIn = useCallback(async (username: string, password: string) => {
    const r = await api.login(username, password);
    store.set(HINT, true);
    setNotice(null);
    setUser(r.user);
    setPreview(null);
    setStatus("in");
    // /auth/me is the source of truth for preview (it is always null right after a login)
  }, []);
  const signOut = useCallback(async () => {
    try { await api.logout(); } catch { /* the cookie may already be gone */ }
    store.remove(HINT);
    setForced(false);
    setUser(null);
    setPreview(null);
    setStatus("out");
  }, []);

  const mustChange = status === "in" && (forced || user?.must_change_password === true);
  const passwordChanged = useCallback(() => { setForced(false); setUser((u) => (u ? { ...u, must_change_password: false } : u)); }, []);
  const value = useMemo<AuthValue>(() => ({ status, user, preview, notice, signIn, signOut, refresh, clearNotice: () => setNotice(null), mustChange, passwordChanged }),
    [status, user, preview, notice, signIn, signOut, refresh, mustChange, passwordChanged]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
export function useAuth(): AuthValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
