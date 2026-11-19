import { Mic, MicOff } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { PRIVATE_UNAVAILABLE } from "@/lib/speech/local";
import { VoiceOptIn } from "./VoiceOptIn";
import { cn } from "@/lib/utils";
import { VOICE_MESSAGES } from "@/lib/speech/controller";
import type { SpeechInput } from "@/hooks/useSpeechInput";

export const PRIVACY_NOTE = "Voice is recognised on your device by your browser. Nothing is sent to AnatoVision.";

/** The off-state: a quiet crossed mic that opens the switch with its explanation (voice input is opt-in). */
function VoiceOffButton({ label, className }: { label: string; className?: string }) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button type="button" aria-label={`Voice input is off. Turn it on for ${label}`} data-testid="voice-off" className={cn("flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted hover:text-ink [@media(pointer:coarse)]:h-12 [@media(pointer:coarse)]:w-12", className)}>
          <MicOff size={16} strokeWidth={1.6} aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent side="top" align="end" className="w-72 p-2"><VoiceOptIn /></PopoverContent>
    </Popover>
  );
}

/**
 * The microphone button: a small plain icon. Tap to start, tap to stop.
 * Voice is opt-in: while it is off the button only opens the switch. If recognition cannot run on the device the mic is disabled (never a cloud fallback).
 * idle = grey mic, listening = red mic + pulsing dot + "Listening…", error = crossed red mic.
 */
export function MicButton({ voice, label = "voice input", className }: { voice: SpeechInput; label?: string; className?: string }) {
  if (!voice.enabled) return <VoiceOffButton label={label} className={className} />;
  if (voice.availability === "unsupported" || voice.availability === "unavailable") {
    const msg = voice.availability === "unsupported" ? VOICE_MESSAGES.unsupported : PRIVATE_UNAVAILABLE;
    return (
      <span className={cn("inline-flex", className)}>
        <button type="button" disabled aria-label={msg} data-testid="voice-unavailable" className="flex h-8 w-8 items-center justify-center rounded-full text-muted opacity-70">
          <MicOff size={16} strokeWidth={1.5} aria-hidden />
        </button>
      </span>
    );
  }
  const { listening, state } = voice;
  return (
    <span className={cn("inline-flex items-center gap-1.5", className)}>
      <span role="status" aria-live="polite" data-testid="voice-status" className={cn("items-center gap-1.5 text-[13px] text-body-2", listening ? "inline-flex" : "sr-only")}>
        {listening ? (<><span className="h-2 w-2 rounded-full bg-accent motion-safe:animate-pulseSoft" aria-hidden />Listening…</>) : state === "error" ? "Voice input problem" : ""}
      </span>
      {/* a plain small icon, no bubble; on touch screens the tap area grows to 48 px (people wear gloves) without the icon changing */}
      <button type="button" onClick={voice.toggle} data-testid="mic-button" aria-pressed={listening} disabled={voice.availability === "checking"}
        aria-label={listening ? `Stop ${label}` : `Start ${label}`}
        className={cn("flex h-7 w-7 shrink-0 items-center justify-center rounded-md transition-colors duration-150 [@media(pointer:coarse)]:h-12 [@media(pointer:coarse)]:w-12",
          listening || state === "error" ? "text-accent" : "text-muted hover:text-ink")}>
        {state === "error" ? <MicOff size={16} strokeWidth={1.6} aria-hidden /> : <Mic size={16} strokeWidth={listening ? 2.2 : 1.6} aria-hidden />}
      </button>
    </span>
  );
}

/** The inline messages: a clear error (mic blocked, page not secure, ...) and the privacy line until voice has been used once. */
export function VoiceNote({ voice, className }: { voice: SpeechInput; className?: string }) {
  if (!voice.enabled) return null;
  return (
    <div className={cn("space-y-1", className)}>
      {voice.availability === "unavailable" && <p role="status" data-testid="voice-private-note" className="text-[13px] text-body-2">{PRIVATE_UNAVAILABLE}</p>}
      {voice.availability === "unsupported" && <p role="status" data-testid="voice-unsupported-note" className="text-[13px] text-body-2">{VOICE_MESSAGES.unsupported}</p>}
      {voice.message && (
        <p role="alert" data-testid="voice-error" className="flex items-start gap-2 text-[13px] text-accent">
          <span className="min-w-0 flex-1">{voice.message}</span>
          <button type="button" onClick={voice.dismissError} className="shrink-0 underline underline-offset-2">Dismiss</button>
        </p>
      )}
      {voice.usable && (voice.firstUse || voice.listening) && <p data-testid="voice-privacy" className="text-[12px] text-muted">{PRIVACY_NOTE}</p>}
    </div>
  );
}
