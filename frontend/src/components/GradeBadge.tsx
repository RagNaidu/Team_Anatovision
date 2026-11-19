import { CircleQuestionMark, ShieldCheck, TriangleAlert } from "lucide-react";
import { gradeInfo } from "@/lib/grade";
import { cn } from "@/lib/utils";

/** The second-model check of an answer, in words and an icon (never colour only). Nothing for grade "off". `data-grade` is kept for tests. */
export function GradeBadge({ grade, className, size = 13 }: { grade?: string | null; className?: string; size?: number }) {
  const info = gradeInfo(grade);
  if (!info) return null;
  const Icon = info.icon === "check" ? ShieldCheck : info.icon === "warn" ? TriangleAlert : CircleQuestionMark;
  return (
    <p className={cn("flex items-start gap-1.5 text-[13px]", info.warning ? "text-body-2" : "text-muted", className)} data-grade={grade} data-testid="grade-badge">
      <Icon size={size + 1} strokeWidth={1.5} className={cn("mt-[2px] shrink-0", info.warning && "text-accent")} aria-hidden />
      <span>{info.label}</span>
    </p>
  );
}
