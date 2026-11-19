// Builds the Credits data from the project's own files (package.json, requirements.txt, the OpenStax ATTRIBUTION.md), never by hand.
// Pure (no fs, no imports): unit-tested. scripts/gen-credits.ts reads the files and writes src/generated/credits.json.
export interface Library { name: string; version: string; kind: "frontend" | "backend"; licence: string }
export interface Book { title: string; publisher: string; licence: string; licenceUrl: string; url: string }
export interface Credits { books: Book[]; libraries: Library[] }

/** A markdown table row "| **Title** | Anatomy and Physiology 2e |" -> {Title: "Anatomy ..."} (bold and links reduced to their text). */
export function parseAttribution(md: string): Book | null {
  const rows: Record<string, string> = {};
  for (const line of md.split(/\r?\n/)) {
    const m = line.match(/^\|\s*\*{0,2}([^|*]+?)\*{0,2}\s*\|\s*(.+?)\s*\|\s*$/);
    if (m && m[1].trim() && !/^-+$/.test(m[1].trim())) rows[m[1].trim()] = m[2].replace(/\*\*/g, "").trim();
  }
  const title = rows["Title"], publisher = rows["Publisher"], licence = rows["Licence"] ?? rows["License"], url = rows["Book page"];
  if (!title || !licence) return null;
  const lic = licence.match(/^(.*?)(?:,\s*)?(https?:\/\/\S+)?$/);
  const licenceName = (lic?.[1] ?? licence).replace(/\s*\([^)]*\)\s*$/, "").trim() || licence;
  const short = (licence.match(/\(([^)]+)\)/)?.[1] ?? "").trim();
  return { title, publisher: publisher ?? "", licence: short || licenceName, licenceUrl: lic?.[2] ?? "", url: url ?? "" };
}

export function parsePackageJson(pkg: { dependencies?: Record<string, string> }, licenceOf: (name: string) => string = () => ""): Library[] {
  return Object.entries(pkg.dependencies ?? {}).map(([name, v]) => ({ name, version: v.replace(/^[\^~>=<\s]+/, ""), kind: "frontend" as const, licence: licenceOf(name) }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** requirements.txt: one package per line; comments, blanks, "-r other.txt" and options are skipped; "pkg==1.2" or "pkg>=1" keep the version. */
export function parseRequirements(text: string): Library[] {
  const out: Library[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/#.*$/, "").trim();
    if (!line || line.startsWith("-")) continue;
    const m = line.match(/^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(?:(?:==|>=|<=|~=|>|<)\s*([^\s;,]+))?/);
    if (m) out.push({ name: m[1], version: m[2] ?? "", kind: "backend", licence: "" });
  }
  return out.sort((a, b) => a.name.localeCompare(b.name));
}

export function buildCredits(parts: { attribution: string | null; pkg: { dependencies?: Record<string, string> }; requirements: string; licenceOf?: (name: string) => string; previous?: Credits | null }): Credits {
  const book = parts.attribution ? parseAttribution(parts.attribution) : null;
  const books = book ? [book] : parts.previous?.books ?? [];
  return { books, libraries: [...parsePackageJson(parts.pkg, parts.licenceOf), ...parseRequirements(parts.requirements)] };
}
