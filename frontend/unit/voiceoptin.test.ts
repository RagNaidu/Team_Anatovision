import test from "node:test";
import assert from "node:assert/strict";
import { OPT_IN_KEY, PRIVATE_UNAVAILABLE, availability, localSupport, readOptIn, writeOptIn, type StorageLike } from "../src/lib/speech/local.ts";
import { SpeechController, VOICE_MESSAGES, type RecognitionLike } from "../src/lib/speech/controller.ts";

const mem = (): StorageLike & { data: Map<string, string> } => { const data = new Map<string, string>(); return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => void data.set(k, v), removeItem: (k) => void data.delete(k) }; };

test("voice is OFF by default and only on after the person turns it on", () => {
  const s = mem();
  assert.equal(readOptIn(s), false);
  writeOptIn(s, true); assert.equal(readOptIn(s), true); assert.equal(s.data.get(OPT_IN_KEY), "1");
  writeOptIn(s, false); assert.equal(readOptIn(s), false);
  assert.equal(readOptIn(null), false);
  const broken: StorageLike = { getItem() { throw new Error("x"); }, setItem() { throw new Error("x"); } };
  assert.equal(readOptIn(broken), false); assert.doesNotThrow(() => writeOptIn(broken, true));
});

test("what the mic area shows", () => {
  assert.equal(availability(false, true, "ready"), "off");              // off wins over everything
  assert.equal(availability(true, false, "pending"), "unsupported");
  assert.equal(availability(true, true, "pending"), "checking");
  assert.equal(availability(true, true, "ready"), "ready");
  assert.equal(availability(true, true, "unavailable"), "unavailable");
});

test("on-device recognition is 'ready' only when the browser says available for processLocally", async () => {
  const calls: unknown[] = [];
  const mk = (answer: string | Error) => Object.assign(function SR() {}, { available: async (o: unknown) => { calls.push(o); if (answer instanceof Error) throw answer; return answer; } });
  assert.equal(await localSupport(mk("available")), "ready");
  assert.deepEqual(calls[0], { langs: ["en-US"], processLocally: true });
  assert.equal(await localSupport(mk("downloadable")), "unavailable");
  assert.equal(await localSupport(mk("unavailable")), "unavailable");
  assert.equal(await localSupport(mk(new Error("boom"))), "unavailable");
  assert.equal(await localSupport(function SR() {}), "unavailable");        // no SpeechRecognition.available(): cannot prove it is local (Safari, older Chrome)
  assert.equal(await localSupport(null), "unavailable");
});

test("the unavailable message is the one that was asked for", () => {
  assert.equal(PRIVATE_UNAVAILABLE, "Voice input isn't available privately in this browser. Type your question instead.");
  assert.equal(VOICE_MESSAGES["not-private"], PRIVATE_UNAVAILABLE);
});

class Rec implements RecognitionLike {
  static last: Rec | null = null; static honours = true; static started = 0;
  lang = ""; continuous = false; interimResults = false;
  onresult: RecognitionLike["onresult"] = null; onerror: RecognitionLike["onerror"] = null; onend: RecognitionLike["onend"] = null;
  private _local: boolean | undefined;
  constructor() { Rec.last = this; }
  get processLocally() { return this._local; }
  set processLocally(v: boolean | undefined) { if (Rec.honours) this._local = v; }      // an engine that ignores the property keeps it undefined
  start() { Rec.started++; } stop() { queueMicrotask(() => this.onend?.()); } abort() {}
}
const ctl = (requireLocal: boolean) => new SpeechController({ ctor: Rec, getText: () => "", onText: () => {}, requireLocal, secure: () => true });

test("with requireLocal the recogniser is told processLocally = true before it starts", () => {
  Rec.honours = true; Rec.started = 0;
  const c = ctl(true);
  assert.equal(c.start(), true);
  assert.equal(Rec.last!.processLocally, true); assert.equal(Rec.started, 1);
});

test("if the browser ignores processLocally, listening does NOT start (no cloud fallback)", () => {
  Rec.honours = false; Rec.started = 0;
  const c = ctl(true);
  assert.equal(c.start(), false);
  assert.equal(c.error, "not-private"); assert.equal(Rec.started, 0);
  Rec.honours = true;
});

test("a missing on-device language pack is reported as not private, not as a network problem", () => {
  Rec.honours = true;
  const c = ctl(true); c.start();
  Rec.last!.onerror?.({ error: "language-not-supported" });
  assert.equal(c.error, "not-private");
});

test("audio is never sent to our backend: the controller has no network code at all", async () => {
  const fs = await import("node:fs");
  const src = ["../src/lib/speech/controller.ts", "../src/lib/speech/local.ts", "../src/hooks/useSpeechInput.ts"].map((p) => fs.readFileSync(new URL(p, import.meta.url), "utf8")).join("\n");
  assert.doesNotMatch(src, /\bfetch\(|XMLHttpRequest|sendBeacon|WebSocket|MediaRecorder|getUserMedia|\/api\//);
});
