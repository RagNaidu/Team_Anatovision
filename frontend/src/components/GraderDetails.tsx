import { Check, TriangleAlert, X } from "lucide-react";
import type { ReviewItem } from "@/lib/types";
import { SUPPORTED_LABEL, problemCount, viewGrader } from "@/lib/graderView";
import { cn } from "@/lib/utils";

/** Professors only: what the grader decided, claim by claim (in words and icons), with the raw JSON underneath. */
export function GraderDetails({ item }: { item: Pick<ReviewItem, "grader"> }) {
  const v = viewGrader(item.grader);
  if (!v || !item.grader) return null;
  return (
    <details className="rounded-lg border border-line px-3 py-2 text-[13px]" data-testid="grader-details">
      <summary className="cursor-pointer text-[14px] text-body-2">View grader details</summary>
      <div className="mt-3 space-y-4">
        <p className="text-muted">Grade shown to the student: <b className="text-ink">{v.grade || "?"}</b>{v.reason && <> · queued because: {v.reason}</>}</p>
        {v.runs.map((r, i) => (
          <section key={i} aria-label={i === 0 ? "First check" : "Check of the rewrite"}>
            <h4 className="font-medium text-ink">{i === 0 ? "First check" : "Check of the rewrite"}: <span data-testid="grader-overall">{r.overall || (r.error ? `could not check (${r.error})` : "no verdict")}</span>
              {r.claims.length > 0 && <span className="font-normal text-muted"> · {problemCount(r)} of {r.claims.length} claims need a look</span>}</h4>
            {r.unsafe && <p className="mt-1 text-accent">Marked out of scope or unsafe.</p>}
            {r.answersQuestion === false && <p className="mt-1 text-accent">Does not answer the question.</p>}
            <ul className="mt-2 space-y-1.5">
              {r.claims.map((c, k) => {
                const bad = c.supported !== "yes" || !c.citationCorrect;
                const Icon = c.supported === "yes" && c.citationCorrect ? Check : c.supported === "no" ? X : TriangleAlert;
                return (
                  <li key={k} className={cn("flex items-start gap-2 rounded-md px-2 py-1.5", bad ? "bg-surface-2" : "")} data-claim-supported={c.supported}>
                    <Icon size={14} strokeWidth={1.75} className={cn("mt-[3px] shrink-0", bad ? "text-accent" : "text-muted")} aria-hidden />
                    <span className="min-w-0">
                      <span className="text-body-2">{c.text}</span>
                      <span className="block text-muted">{SUPPORTED_LABEL[c.supported]} · citation {c.citationCorrect ? "correct" : "wrong or missing"}{c.cited.length > 0 && ` · cited ${c.cited.join(", ")}`}{c.evidence && ` · evidence ${c.evidence}`}</span>
                    </span>
                  </li>
                );
              })}
            </ul>
            {r.feedback && <p className="mt-2 text-muted">Asked the rewrite to: {r.feedback}</p>}
          </section>
        ))}
        {v.rewritten && <section><h4 className="font-medium text-ink">Rewritten answer</h4><p className="mt-1 whitespace-pre-wrap font-serif text-[14px] text-body-2">{v.rewritten}</p></section>}
        <p className="text-muted">Grader model {v.graderModel || "?"} · answer model {v.answerModel || "?"} · prompt {v.promptVersion || "?"}</p>
        <details><summary className="cursor-pointer text-muted">Raw JSON</summary>
          <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-surface-2 p-3 text-[12px]">{JSON.stringify(item.grader, null, 2)}</pre>
        </details>
      </div>
    </details>
  );
}
