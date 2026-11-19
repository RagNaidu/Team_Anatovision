// Is on-device speech recognition available? Pure (no imports): unit-tested with a mocked SpeechRecognition.
// Rule: audio never leaves the device by our doing. If the browser cannot PROVE recognition runs locally, voice is switched off (we never fall back to the cloud).
export const PRIVATE_UNAVAILABLE = "Voice input isn't available privately in this browser. Type your question instead.";

export type LocalSupport = "ready" | "unavailable";
interface WithAvailable { available?: (o: { langs: string[]; processLocally: boolean }) => Promise<string> | string }

/** "ready" only when the browser's SpeechRecognition.available({processLocally: true}) says "available". No such API (Safari, older Chrome), "downloadable",
 *  "unavailable", an error: all "unavailable". */
export async function localSupport(ctor: unknown, lang = "en-US"): Promise<LocalSupport> {
  if (!ctor) return "unavailable";
  const api = ctor as WithAvailable;
  if (typeof api.available !== "function") return "unavailable";
  try {
    return (await api.available({ langs: [lang], processLocally: true })) === "available" ? "ready" : "unavailable";
  } catch { return "unavailable"; }
}

// ---- the opt-in: off unless the person turns it on (this browser only; storage can be blocked, so nothing here throws)
export const OPT_IN_KEY = "av_voice_on";
export interface StorageLike { getItem(k: string): string | null; setItem(k: string, v: string): void; removeItem?(k: string): void }
export function readOptIn(storage: StorageLike | null | undefined): boolean {
  try { return storage?.getItem(OPT_IN_KEY) === "1"; } catch { return false; }
}
export function writeOptIn(storage: StorageLike | null | undefined, on: boolean): void {
  try { if (on) storage?.setItem(OPT_IN_KEY, "1"); else if (storage?.removeItem) storage.removeItem(OPT_IN_KEY); else storage?.setItem(OPT_IN_KEY, "0"); } catch { /* the choice just is not remembered */ }
}

/** What the mic area shows. */
export type VoiceAvailability = "off" | "checking" | "ready" | "unavailable" | "unsupported";
export function availability(enabled: boolean, hasCtor: boolean, local: LocalSupport | "pending"): VoiceAvailability {
  if (!enabled) return "off";
  if (!hasCtor) return "unsupported";
  if (local === "pending") return "checking";
  return local;
}
