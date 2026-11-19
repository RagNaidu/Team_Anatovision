import { useId } from "react";
import { useVoiceOptIn } from "@/hooks/useVoiceOptIn";
import { useMeta } from "@/hooks/useMeta";
import { cn } from "@/lib/utils";

/** The voice on/off switch with its one-line explanation and the server's voice note. Off by default. */
export function VoiceOptIn({ className }: { className?: string }) {
  const { enabled, setEnabled } = useVoiceOptIn();
  const meta = useMeta();
  const id = useId();
  return (
    <div className={cn("rounded-lg border border-line bg-surface p-3", className)} data-testid="voice-optin">
      <div className="flex items-center justify-between gap-3">
        <label htmlFor={id} className="text-[14px] font-medium text-ink">Voice input</label>
        <button id={id} type="button" role="switch" aria-checked={enabled} onClick={() => setEnabled(!enabled)} data-testid="voice-switch"
          className={cn("relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border border-line-strong transition-colors duration-150", enabled ? "bg-accent" : "bg-surface-2")}>
          <span className="sr-only">{enabled ? "On" : "Off"}</span>
          <span aria-hidden className={cn("inline-block h-4 w-4 rounded-full bg-white shadow transition-transform duration-150", enabled ? "translate-x-[22px]" : "translate-x-[3px] !bg-muted")} />
        </button>
      </div>
      <p className="mt-1 text-[13px] text-body-2">Speak your question instead of typing it. It stays off until you turn it on, and it is {enabled ? "on" : "off"} now.</p>
      {meta?.voice_note && <p className="mt-1 text-[12px] text-muted" data-testid="voice-note">{meta.voice_note}</p>}
    </div>
  );
}
