import { useState } from "react";
import { Flag, ThumbsDown, ThumbsUp } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { nextThumb, thanksFor, thumbValue, type Thumb } from "@/lib/feedback";
import { FlagDialog } from "./FlagDialog";


/** Thumbs up / down (the student's own, replaceable, removable) and "Report a mistake". Keyboard reachable, state in aria-pressed. */
export function AnswerFeedback({ messageId, initial }: { messageId: string; initial?: Thumb }) {
  const [thumb, setThumb] = useState<Thumb>(initial ?? null);
  const [thanks, setThanks] = useState("");
  const [err, setErr] = useState("");
  const [flagOpen, setFlagOpen] = useState(false);

  async function choose(v: "up" | "down") {
    const next = nextThumb(thumb, v);          // pressing the chosen thumb again takes it back
    const before = thumb;
    setThumb(next); setErr(""); setThanks(thanksFor(next));
    try { await api.feedbackMessage(messageId, thumbValue(next)); }
    catch (e) { setThumb(before); setThanks(""); setErr(errorMessage(e, "Couldn't save that. Try again.")); }
  }
  const btn = (v: "up" | "down", label: string, Icon: typeof ThumbsUp) => (
    <button type="button" aria-pressed={thumb === v} aria-label={label} title={label} onClick={() => void choose(v)} data-testid={`thumb-${v}`}
      className={cn("inline-flex items-center rounded-md px-2 py-1 hover:bg-surface-2 hover:text-body-2", thumb === v && "bg-surface-2 text-ink")}>
      <Icon size={14} strokeWidth={thumb === v ? 2 : 1.5} aria-hidden />
    </button>
  );
  return (
    <>
      {btn("up", "This answer helped", ThumbsUp)}
      {btn("down", "This answer did not help", ThumbsDown)}
      <button type="button" onClick={() => setFlagOpen(true)} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 hover:bg-surface-2 hover:text-body-2">
        <Flag size={14} strokeWidth={1.5} aria-hidden /> Report a mistake
      </button>
      <FlagDialog messageId={messageId} open={flagOpen} onOpenChange={setFlagOpen} />
      <span role="status" className={cn("ml-1 text-[12px]", err && "text-accent")}>{err || thanks}</span>
    </>
  );
}
