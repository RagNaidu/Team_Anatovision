import { InfoPage } from "./InfoPage";
import { VoiceOptIn } from "@/components/voice/VoiceOptIn";
import { useMeta } from "@/hooks/useMeta";
import { contactFrom, privacySections } from "@/lib/privacy";

const CONTACT = contactFrom(import.meta.env.VITE_PRIVACY_CONTACT as string | undefined);

export default function Privacy() {
  const meta = useMeta();
  return (
    <InfoPage title="Privacy" intro="What AnatoVision stores about you, who sees it, and for how long.">
      {privacySections(meta, CONTACT).map((s) => (
        <section key={s.id} aria-labelledby={`p-${s.id}`} data-testid={`privacy-${s.id}`}>
          <h2 id={`p-${s.id}`} className="font-serif text-[20px] font-semibold text-ink">{s.title}</h2>
          <div className="mt-2 space-y-2 text-[15px] leading-relaxed text-body-2">{s.body.map((p, i) => <p key={i}>{p}</p>)}</div>
          {s.id === "voice" && <div className="mt-3"><VoiceOptIn /></div>}
        </section>
      ))}
    </InfoPage>
  );
}
