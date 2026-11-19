import { Link } from "react-router-dom";
import { cn } from "@/lib/utils";

export const ATTRIBUTION_LINE = "Includes OpenStax Anatomy and Physiology 2e (CC BY-NC-SA 4.0). For non-commercial course use.";

/** Privacy and Credits: on every page (login, the sidebar, the info pages). */
export function LegalLinks({ className, dark = false }: { className?: string; dark?: boolean }) {
  const cls = dark ? "text-side-muted hover:text-side-ink" : "text-muted hover:text-ink";
  return (
    <nav aria-label="About this site" className={cn("flex items-center gap-3 text-[12px]", className)}>
      <Link to="/privacy" className={cn("underline underline-offset-2", cls)}>Privacy</Link>
      <Link to="/credits" className={cn("underline underline-offset-2", cls)}>Credits</Link>
    </nav>
  );
}
