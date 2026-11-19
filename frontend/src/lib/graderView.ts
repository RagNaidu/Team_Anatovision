// Turns the grader JSON that the review queue item carries (professors only) into rows a person can read. Pure: unit-tested.
export interface ClaimRow { text: string; supported: "yes" | "partial" | "no"; citationCorrect: boolean; evidence: string; cited: string[] }
export interface RunView { overall: string; claims: ClaimRow[]; answersQuestion: boolean | null; unsafe: boolean; feedback: string; error: string; model: string }
export interface GraderView { runs: RunView[]; reason: string; grade: string; graderModel: string; answerModel: string; promptVersion: string; rewritten: string }

const str = (v: unknown) => (typeof v === "string" ? v : "");
const supportedOf = (v: unknown): ClaimRow["supported"] => (v === "yes" || v === "partial" || v === "no" ? v : "no");

export function viewGrader(g: Record<string, unknown> | null | undefined): GraderView | null {
  if (!g || typeof g !== "object") return null;
  const runsRaw = Array.isArray(g.grader) ? g.grader : [];
  const runs: RunView[] = runsRaw.filter((r): r is Record<string, unknown> => !!r && typeof r === "object").map((r) => ({
    overall: str(r.overall),
    claims: (Array.isArray(r.claims) ? r.claims : []).filter((c): c is Record<string, unknown> => !!c && typeof c === "object").map((c) => ({
      text: str(c.text), supported: supportedOf(c.supported), citationCorrect: c.citation_correct === true, evidence: str(c.evidence_id),
      cited: Array.isArray(c.cited_ids) ? c.cited_ids.filter((x): x is string => typeof x === "string") : [],
    })),
    answersQuestion: typeof r.answers_question === "boolean" ? r.answers_question : null,
    unsafe: r.out_of_scope_or_unsafe === true, feedback: str(r.feedback_for_regen), error: str(r.error), model: str(r.model),
  }));
  if (runs.length === 0 && !str(g.reason)) return null;
  return { runs, reason: str(g.reason), grade: str(g.grade), graderModel: str(g.grader_model), answerModel: str(g.answer_model), promptVersion: str(g.prompt_version), rewritten: str(g.regenerated_answer) };
}

/** How many claims are not fully supported or are wrongly cited in a run. */
export function problemCount(run: RunView): number {
  return run.claims.filter((c) => c.supported !== "yes" || !c.citationCorrect).length;
}

export const SUPPORTED_LABEL: Record<ClaimRow["supported"], string> = { yes: "Supported", partial: "Only partly supported", no: "Not supported" };
