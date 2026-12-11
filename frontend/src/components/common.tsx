import { ChangeEvent, ReactNode, useState } from "react";
import { api, uploadFile } from "../api";
import type { ImportPreview, ImportRow } from "../types";

export function Banner({ kind, children }: { kind: "ok" | "error"; children: ReactNode }) {
  return <div className={kind === "ok" ? "info" : "error"} role={kind === "ok" ? "status" : "alert"}>{children}</div>;
}

export function Pager({ page, pages, count, onPage }: { page: number; pages: number; count: number; onPage: (p: number) => void }) {
  return (
    <div className="pager">
      <button disabled={page <= 1} onClick={() => onPage(page - 1)}>‹ Précédent</button>
      <span>Page {page} / {pages} — {count} élément(s)</span>
      <button disabled={page >= pages} onClick={() => onPage(page + 1)}>Suivant ›</button>
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return <label>{label}{children}{hint && <span className="small muted">{hint}</span>}</label>;
}

const ACTION_LABEL: Record<ImportRow["action"], string> = { create: "Création", update: "Mise à jour", unchanged: "Inchangé", error: "Erreur" };

export function ImportWizard({ title, basePath, hint, describe, onDone, onClose }: {
  title: string; basePath: string; hint: string; describe: (r: ImportRow) => string; onDone: () => void; onClose: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const [inputKey, setInputKey] = useState(0); // remount the file input after an import so the same file can be picked again

  async function choose(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0] ?? null;
    setFile(f); setPreview(null); setError(""); setDone("");
    if (!f) return;
    setBusy(true);
    try { setPreview(await uploadFile<ImportPreview>(`${basePath}/preview/`, f)); } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  async function apply() {
    if (!file) return;
    setBusy(true); setError("");
    try {
      const r = await uploadFile<{ summary: Record<string, number> }>(`${basePath}/`, file);
      setDone(`Import terminé : ${r.summary.create} créé(s), ${r.summary.update} mis à jour, ${r.summary.unchanged} inchangé(s).`);
      setPreview(null); setFile(null); setInputKey((k) => k + 1); onDone();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  const s = preview?.summary;
  return (
    <div className="card wizard">
      <div className="toolbar"><h3 style={{ margin: 0 }}>{title}</h3><span className="spacer" /><button onClick={onClose}>Fermer</button></div>
      <p className="muted small">{hint}</p>
      <input key={inputKey} type="file" aria-label="Fichier à importer" accept=".csv,.txt,.xlsx" onChange={choose} />
      {busy && <p className="muted">Traitement…</p>}
      {error && <Banner kind="error">{error}</Banner>}
      {done && <Banner kind="ok">{done}</Banner>}
      {preview && s && (
        <>
          <p data-testid="import-summary"><b>{s.create}</b> à créer · <b>{s.update}</b> à mettre à jour · <b>{s.unchanged}</b> inchangé(s) · <b className={s.error ? "neg" : ""}>{s.error}</b> erreur(s)</p>
          <div className="scroll">
            <table className="grid"><thead><tr><th>Ligne</th><th>Contenu</th><th>Action</th><th>Détail</th></tr></thead>
              <tbody>
                {preview.rows.filter((r) => r.action !== "unchanged").slice(0, 200).map((r) => (
                  <tr key={r.line} className={r.action === "error" ? "row-error" : ""}>
                    <td>{r.line}</td><td>{describe(r)}</td><td>{ACTION_LABEL[r.action]}</td><td>{r.message || (r.changes ?? []).join(", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {preview.truncated && <p className="muted small">Aperçu limité aux 500 premières lignes (l'import traite tout le fichier).</p>}
          <button className="primary" disabled={busy || s.error > 0 || s.create + s.update === 0} onClick={apply}>Importer</button>
          {s.error > 0 && <span className="neg small"> Corrigez les erreurs : rien n'est importé tant qu'il en reste.</span>}
        </>
      )}
    </div>
  );
}

export async function call<T>(path: string, method: string, body?: unknown): Promise<T> {
  return api<T>(path, { method, body });
}
