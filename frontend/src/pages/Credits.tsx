import { InfoPage } from "./InfoPage";
import { useMeta } from "@/hooks/useMeta";
import credits from "@/generated/credits.json";
import type { Credits as CreditsData } from "@/lib/credits";

const data = credits as CreditsData;

/** Where the text comes from and which open-source software the app is built on. The lists are generated (npm run credits), not typed by hand. */
export default function Credits() {
  const meta = useMeta();
  return (
    <InfoPage title="Credits" intro="AnatoVision is for non-commercial use in this anatomy course.">
      <section aria-labelledby="c-notes" data-testid="credits-notes">
        <h2 id="c-notes" className="font-serif text-[20px] font-semibold text-ink">Course notes and dissection guides</h2>
        <p className="mt-2 text-[15px] leading-relaxed text-body-2">The lecture notes and the dissection guides are by Dr. Stuart Inglis, School of Medicine, University at Buffalo. Answers are based on them first.</p>
      </section>
      <section aria-labelledby="c-books" data-testid="credits-books">
        <h2 id="c-books" className="font-serif text-[20px] font-semibold text-ink">Reference text</h2>
        <ul className="mt-2 space-y-3 text-[15px] leading-relaxed text-body-2">
          {data.books.map((b) => (
            <li key={b.title}>
              <a href={b.url} target="_blank" rel="noopener noreferrer" className="text-accent underline underline-offset-2">{b.title}</a> by {b.publisher}, licensed under{" "}
              <a href={b.licenceUrl} target="_blank" rel="noopener noreferrer" className="text-accent underline underline-offset-2">{b.licence}</a>. Text was extracted and reformatted; passages shown in answers stay short and are credited.
            </li>
          ))}
          {meta?.web_fallback && <li>Some answers may quote short passages from Wikipedia, licensed under CC BY-SA 4.0. They are labelled as coming from outside the course notes.</li>}
        </ul>
        <p className="mt-3 text-[14px] text-muted">The OpenStax licence allows non-commercial use only, and adaptations must be shared under the same licence. For that reason this app is for non-commercial course use.</p>
      </section>
      <section aria-labelledby="c-libs" data-testid="credits-libraries">
        <h2 id="c-libs" className="font-serif text-[20px] font-semibold text-ink">Open-source software</h2>
        {(["frontend", "backend"] as const).map((kind) => (
          <div key={kind} className="mt-3">
            <h3 className="text-[14px] font-medium text-ink">{kind === "frontend" ? "In your browser" : "On the server"}</h3>
            <ul className="mt-1 columns-2 gap-6 text-[14px] text-body-2 max-sm:columns-1">
              {data.libraries.filter((l) => l.kind === kind).map((l) => <li key={l.name} className="break-inside-avoid">{l.name}{l.version ? ` ${l.version}` : ""}{l.licence ? ` (${l.licence})` : ""}</li>)}
            </ul>
          </div>
        ))}
      </section>
    </InfoPage>
  );
}
