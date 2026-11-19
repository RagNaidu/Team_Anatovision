import { useCallback, useSyncExternalStore } from "react";
import { OPT_IN_KEY, readOptIn, writeOptIn } from "@/lib/speech/local";

const listeners = new Set<() => void>();
const storage = () => { try { return window.localStorage; } catch { return null; } };
const subscribe = (fn: () => void) => { listeners.add(fn); const on = (e: StorageEvent) => { if (e.key === OPT_IN_KEY) fn(); }; window.addEventListener("storage", on); return () => { listeners.delete(fn); window.removeEventListener("storage", on); }; };

/** Voice input is OFF until the person turns it on; the choice is remembered in this browser only. */
export function useVoiceOptIn(): { enabled: boolean; setEnabled: (on: boolean) => void } {
  const enabled = useSyncExternalStore(subscribe, () => readOptIn(storage()), () => false);
  const setEnabled = useCallback((on: boolean) => { writeOptIn(storage(), on); listeners.forEach((l) => l()); }, []);
  return { enabled, setEnabled };
}
