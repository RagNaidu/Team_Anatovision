import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Download, TriangleAlert, Upload } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import type { ImportPreview } from "@/lib/types";
import { OneTimeFile, PASSWORD_FILE_WARNING, canConfirm, countPasswords, passwordFileName } from "@/lib/roster";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/misc";
import { AdminFrame } from "./shared";

/** Hand a text to the browser as a file download. The Blob URL is revoked at once. */
function download(text: string, name: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export default function ImportStudents() {
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [fileName, setFileName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<number | null>(null);        // how many accounts were made (a number, never a password)
  const [downloaded, setDownloaded] = useState(false);
  const file = useRef(new OneTimeFile());                              // the passwords live here, outside React state, until the download
  const [pending, setPending] = useState(false);
  useEffect(() => () => file.current.drop(), []);

  async function choose(f: File | null) {
    if (!f) return;
    setBusy(true); setError(null); setPreview(null); setCreated(null); setDownloaded(false); file.current.drop(); setPending(false); setFileName(f.name);
    try { setPreview(await api.adminImportPreview(f)); } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  }
  async function confirm() {
    if (!preview || !canConfirm(preview)) return;
    setBusy(true); setError(null);
    try {
      const csv = await api.adminImportConfirm(preview.import_id);
      file.current.set(csv);
      setCreated(countPasswords(csv)); setPending(true); setPreview(null);
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  }
  function save() {
    const text = file.current.take();                                  // once: the text is forgotten here
    if (text === null) return;
    download(text, passwordFileName());
    setPending(false); setDownloaded(true);
  }

  return (
    <AdminFrame title="Import students" sub="Create student accounts from a class list. Nothing is created until you confirm." wide>
      <p className="text-[14px] text-body-2">
        A CSV file with the columns <b>username</b> (required), <b>name</b> and <b>lectures</b> (lecture ids separated by semicolons). Up to 300 rows.{" "}
        <a href="/students-template.csv" download className="text-accent underline underline-offset-2" data-testid="template-link">Download a template</a>.{" "}
        <Link to="/admin/access" className="text-accent underline underline-offset-2">Back to Access</Link>
      </p>
      <div className="mt-4">
        <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-line-strong bg-surface px-4 py-2 text-[14px] hover:bg-surface-2">
          <Upload size={16} strokeWidth={1.5} aria-hidden /> Choose a CSV file
          <input type="file" accept=".csv,text/csv" className="sr-only" aria-label="Class list CSV" onChange={(e) => { void choose(e.target.files?.[0] ?? null); e.target.value = ""; }} />
        </label>
        {fileName && <span className="ml-3 text-[13px] text-muted">{fileName}</span>}
      </div>
      {error && <Notice tone="error" className="mt-4">{error}</Notice>}

      {preview && (
        <section className="mt-6" aria-label="Preview">
          <p className="text-[14px]" data-testid="import-summary"><b>{preview.valid}</b> of {preview.total} rows are ready{preview.invalid > 0 && <>, <b className="text-accent">{preview.invalid}</b> with a problem</>}.</p>
          <div data-testid="import-preview">
          <ul className="mt-2 space-y-2 sm:hidden" aria-label="Rows to import">
            {preview.rows.map((r) => (
              <li key={r.row} className={"rounded-xl border px-3 py-2.5 text-[14px] " + (r.problems.length ? "border-accent bg-surface-2" : "border-line bg-surface")}>
                <p className="break-all font-medium">{r.username || "(empty username)"} <span className="font-normal text-muted">row {r.row}</span></p>
                {r.name && <p className="text-body-2">{r.name}</p>}
                {r.lectures.length > 0 && <p className="text-[13px] text-muted">{r.lectures.join(", ")}</p>}
                {r.problems.length > 0 && <p className="mt-1 flex items-start gap-1 text-accent"><TriangleAlert size={14} strokeWidth={1.5} className="mt-[3px] shrink-0" aria-hidden />{r.problems.join(" ")}</p>}
              </li>
            ))}
          </ul>
          <div className="mt-2 hidden overflow-x-auto rounded-xl border border-line sm:block">
            <table className="w-full min-w-[560px] text-left text-[14px]">
              <thead className="bg-surface-2 text-[13px] text-muted"><tr><th className="px-3 py-2">Row</th><th className="px-3 py-2">Username</th><th className="px-3 py-2">Name</th><th className="px-3 py-2">Lectures</th><th className="px-3 py-2">Problem</th></tr></thead>
              <tbody>
                {preview.rows.map((r) => (
                  <tr key={r.row} className="border-t border-line align-top">
                    <td className="px-3 py-2 text-muted">{r.row}</td><td className="px-3 py-2">{r.username || "(empty)"}</td><td className="px-3 py-2">{r.name}</td>
                    <td className="px-3 py-2">{r.lectures.join(", ")}</td>
                    <td className="px-3 py-2 text-accent">{r.problems.length ? <span className="inline-flex items-start gap-1"><TriangleAlert size={14} strokeWidth={1.5} className="mt-[3px] shrink-0" aria-hidden />{r.problems.join(" ")}</span> : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <Button onClick={() => void confirm()} disabled={busy || !canConfirm(preview)}>{busy ? "Creating…" : `Create ${preview.valid} account${preview.valid === 1 ? "" : "s"}`}</Button>
            {!canConfirm(preview) && <span className="text-[13px] text-muted">Fix the rows with a problem in your file and choose it again.</span>}
          </div>
        </section>
      )}

      {created !== null && (
        <section className="mt-6 rounded-xl border border-line-strong bg-surface p-5" aria-label="Temporary passwords" data-testid="passwords-ready">
          <h2 className="font-serif text-[20px] font-semibold">{created} account{created === 1 ? "" : "s"} created</h2>
          <p role="alert" className="mt-2 flex items-start gap-2 text-[14px] font-medium text-accent"><TriangleAlert size={16} strokeWidth={1.5} className="mt-[2px] shrink-0" aria-hidden />{PASSWORD_FILE_WARNING}</p>
          <p className="mt-1 text-[13px] text-muted">Each student signs in with their own temporary password and must choose a new one. The file can be downloaded one time only.</p>
          <div className="mt-4">
            <Button onClick={save} disabled={!pending}><Download size={16} strokeWidth={1.5} aria-hidden /> {downloaded ? "Downloaded" : "Download the passwords (CSV)"}</Button>
          </div>
          {downloaded && <p className="mt-2 text-[13px] text-muted">The passwords are no longer kept in this page.</p>}
        </section>
      )}
    </AdminFrame>
  );
}
