// Production build guards. Pure (no fs, no process): unit-tested. The two scripts check-build-env.ts (before the build) and check-dist.ts (after it) call these.
export const ALLOW_CROSS_ORIGIN = "VITE_ALLOW_CROSS_ORIGIN_API";

const truthy = (v: string | undefined) => ["1", "true", "yes", "on"].includes((v ?? "").trim().toLowerCase());

/** Problems with the build ENVIRONMENT. A production build must not know about the mock (it is a development tool), and must call the API on the page's own origin. */
export function envProblems(env: Record<string, string | undefined>): string[] {
  const out: string[] = [];
  if (env.VITE_USE_MOCK !== undefined) {
    out.push(`VITE_USE_MOCK is set (to "${env.VITE_USE_MOCK}"). Unset it: the mock backend exists only in development builds, and a production build never uses it.`);
  }
  for (const name of ["VITE_API_URL", "VITE_API_BASE"]) {
    const v = (env[name] ?? "").trim();
    if (v && !v.startsWith("/") && !truthy(env[ALLOW_CROSS_ORIGIN])) {
      out.push(`${name}="${v}" points at another origin than the page. The default is empty (same origin: nginx serves the app and /api together). If a cross-origin API is intended, set ${ALLOW_CROSS_ORIGIN}=1 explicitly (the backend must then allow that origin with credentials).`);
    }
  }
  return out;
}

/** KEY=VALUE lines of a .env file (comments and blanks skipped, quotes removed). */
export function parseEnvFile(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const m = line.match(/^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/);
    if (m) out[m[1]] = m[2].replace(/^["']|["']$/g, "").trim();
  }
  return out;
}

export interface DistFile { path: string; text: string | null }   // text null = a binary file (only its name is checked)

/** Text that must never be in a production bundle: the mock's accounts and banner words. Case-sensitive on purpose ("Dr. Inglis" is real text, `inglis` as a username is not). */
export const DEMO_PATTERNS: [RegExp, string][] = [
  [/\bstudent[12]\b/, "demo account name student1/student2"],
  [/["'`]inglis["'`]/, "demo account name inglis"],
  [/av_mock_session/, "the mock's session key"],
  [/Any password works/i, "a demo-password hint"],
  [/Temp-Pass-\d+/, "mock temporary password"],
  [/\bVITE_USE_MOCK\b/, "the mock switch"],
  [/\bDEMO\b/, "a demo banner"],
];

/** Hosts that mean fonts, CDNs or analytics: never allowed in a bundle (everything must be served from our own origin). */
export const FORBIDDEN_HOSTS = /(^|\.)(fonts\.googleapis\.com|fonts\.gstatic\.com|googletagmanager\.com|google-analytics\.com|doubleclick\.net|cdnjs\.cloudflare\.com|cdn\.jsdelivr\.net|jsdelivr\.net|unpkg\.com|code\.jquery\.com|ajax\.googleapis\.com|use\.typekit\.net|use\.fontawesome\.com|plausible\.io|segment\.com|mixpanel\.com|sentry\.io|hotjar\.com|cloudfront\.net)$/i;

/** Every http(s) host that appears in a text. */
export function externalHosts(text: string): string[] {
  const hosts = new Set<string>();
  for (const m of text.matchAll(/\bhttps?:\/\/([A-Za-z0-9.-]+)/g)) hosts.add(m[1].toLowerCase());
  return [...hosts].sort();
}

/** index.html: no inline script, no inline event handler, no external script, stylesheet, font or image. */
export function indexHtmlProblems(html: string): string[] {
  const out: string[] = [];
  for (const m of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
    if (!/\bsrc\s*=/.test(m[1]) ) out.push("an inline <script> (a strict Content-Security-Policy would block it)");
    else if (/\bsrc\s*=\s*["']?https?:\/\//i.test(m[1])) out.push("a <script> loaded from another origin");
  }
  if (/\son[a-z]+\s*=\s*["']/i.test(html)) out.push("an inline event handler attribute (onclick=...)");
  if (/<link\b[^>]*\bhref\s*=\s*["']?(?:https?:)?\/\//i.test(html)) out.push("a <link> to another origin (font, stylesheet or CDN)");
  if (/<(?:img|iframe|source|video|audio)\b[^>]*\bsrc\s*=\s*["']?(?:https?:)?\/\//i.test(html)) out.push("a resource loaded from another origin");
  const hosts = externalHosts(html);
  if (hosts.length) out.push(`external host(s) in index.html: ${hosts.join(", ")}`);
  return out;
}

export interface DistReport { problems: string[]; externalHosts: Record<string, string[]> }

/** The built dist/: no source maps, no demo strings, no forbidden hosts, a clean index.html. Other hosts found (links in text, XML namespaces) are listed, not failed. */
export function distProblems(files: DistFile[]): DistReport {
  const problems: string[] = [];
  const hostsIn: Record<string, string[]> = {};
  for (const f of files) {
    if (/\.map$/i.test(f.path)) problems.push(`${f.path}: a source map was emitted`);
    if (f.text === null) continue;
    if (/\/\/[#@]\s*sourceMappingURL=/.test(f.text) || /\/\*[#@]\s*sourceMappingURL=/.test(f.text)) problems.push(`${f.path}: refers to a source map (sourceMappingURL)`);
    for (const [re, what] of DEMO_PATTERNS) if (re.test(f.text)) problems.push(`${f.path}: contains ${what}`);
    for (const h of externalHosts(f.text)) {
      (hostsIn[h] ??= []).push(f.path);
      if (FORBIDDEN_HOSTS.test(h)) problems.push(`${f.path}: refers to ${h} (fonts, a CDN or analytics must be served from our own origin)`);
    }
    if (/(^|\/)index\.html$/.test(f.path)) for (const p of indexHtmlProblems(f.text)) problems.push(`${f.path}: ${p}`);
  }
  return { problems, externalHosts: hostsIn };
}
