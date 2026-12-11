import { ChangeEvent, useCallback, useEffect, useState } from "react";
import { api, downloadPost, uploadFile } from "../api";
import { useApp } from "../AppContext";

interface BackupStatus {
  engine: string;
  counts: {
    companies: number;
    entries: number;
    entry_lines: number;
    documents: number;
    payslips: number;
    audit_logs: number;
  };
  media_files: number;
  media_bytes: number;
  last_backups: { at: string; user: string; after: { filename?: string; db_sha256?: string; media_files?: number } | null }[];
}

interface VerifyResult {
  valid: boolean;
  manifest: {
    created_at: string;
    engine: string;
    db_sha256: string;
    media_files: { path: string; size: number; sha256: string }[];
    counts: Record<string, number>;
  };
}

export default function Sauvegarde() {
  const { company, can } = useApp();
  const allowed = can("manage_users");
  const [st, setSt] = useState<BackupStatus | null>(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [verified, setVerified] = useState<VerifyResult | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!company || !allowed) return;
    setError("");
    try {
      setSt(await api<BackupStatus>(`/companies/${company.id}/admin/backup/status/`));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [company, allowed]);

  useEffect(() => { load(); }, [load]);

  if (!allowed) {
    return (
      <div>
        <h1>Sauvegarde &amp; restauration</h1>
        <div className="error" role="alert" data-testid="backup-forbidden">
          Accès refusé : seul un administrateur du cabinet (permission « manage_users ») peut accéder aux sauvegardes.
        </div>
      </div>
    );
  }

  async function onDownload() {
    if (!company) return;
    setBusy(true); setError(""); setMsg("");
    try {
      const res = await downloadPost(`/companies/${company.id}/admin/backup/download/`, "compta_ma_backup.tar.gz");
      setMsg(`Sauvegarde téléchargée : ${res.filename}${res.sha256 ? ` (SHA-256 : ${res.sha256.slice(0, 16)}…)` : ""}`);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onVerify(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f || !company) return;
    setBusy(true); setError(""); setMsg(""); setVerified(null);
    try {
      const res = await uploadFile<VerifyResult>(`/companies/${company.id}/admin/backup/verify/`, f);
      setVerified(res);
      setMsg("Archive vérifiée : tous les contrôles d'intégrité SHA-256 (base + pièces INEO) sont valides.");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div data-testid="backup-page">
      <h1>Sauvegarde &amp; restauration</h1>
      <p className="muted">
        Sauvegarde complète vérifiée par empreintes SHA-256 : base de données ({st?.engine ?? "…"}) + pièces privées INEO.
      </p>

      {error && <div className="error" role="alert">{error}</div>}
      {msg && <div className="ok" role="status">{msg}</div>}

      {st && (
        <div className="kpis" style={{ marginBottom: 16 }}>
          <div className="kpi"><span className="kpi-label">Moteur</span><b className="kpi-value">{st.engine}</b></div>
          <div className="kpi"><span className="kpi-label">Sociétés</span><b className="kpi-value">{st.counts.companies}</b></div>
          <div className="kpi"><span className="kpi-label">Écritures</span><b className="kpi-value">{st.counts.entries}</b></div>
          <div className="kpi"><span className="kpi-label">Pièces INEO</span><b className="kpi-value">{st.media_files}</b></div>
          <div className="kpi"><span className="kpi-label">Journal d'audit</span><b className="kpi-value">{st.counts.audit_logs}</b></div>
        </div>
      )}

      <div className="grid2" style={{ alignItems: "start", marginBottom: 16 }}>
        <section className="card">
          <h3>Télécharger une sauvegarde complète (.tar.gz)</h3>
          <p className="muted">
            Génère une archive chiffrée par empreintes SHA-256 (<code>manifest.json</code> + dump base + fichiers privés <code>MEDIA_ROOT</code>).
            Copiez toujours le fichier sur un support externe hors serveur.
          </p>
          <button type="button" className="primary" onClick={onDownload} disabled={busy} data-testid="backup-download-btn">
            {busy ? "Création de l'archive…" : "Télécharger la sauvegarde"}
          </button>
        </section>

        <section className="card">
          <h3>Vérifier l'intégrité d'une archive</h3>
          <p className="muted">
            Contrôle la structure et les empreintes SHA-256 sans modifier la base en cours.
          </p>
          <label>
            Archive <code>.tar.gz</code> à vérifier
            <input type="file" accept=".gz,.tar.gz" onChange={onVerify} disabled={busy} data-testid="backup-verify-input" />
          </label>
          {verified && (
            <div style={{ marginTop: 12, fontSize: 13 }} data-testid="backup-verify-result">
              <span className="badge ok">Archive valide</span>{" "}
              <span>Moteur : <strong>{verified.manifest.engine}</strong></span> ·{" "}
              <span>Pièces : <strong>{verified.manifest.media_files.length}</strong></span> ·{" "}
              <span>Écritures : <strong>{verified.manifest.counts.entries ?? 0}</strong></span>
            </div>
          )}
        </section>
      </div>

      <section className="card" style={{ marginBottom: 16 }}>
        <h3>Restauration (ligne de commande sécurisée)</h3>
        <p className="muted">
          Par sécurité, la restauration complète s'effectue uniquement côté serveur avec confirmation explicite (<code>--yes</code>) après vérification automatique des empreintes SHA-256 :
        </p>
        <pre style={{ background: "#f5f5f5", padding: 12, borderRadius: 6, overflowX: "auto" }}>
{`# Vérifier une archive sans rien modifier :
python manage.py restore_compta backups/compta_ma_YYYYMMDD_HHMMSS.tar.gz --verify-only

# Restaurer la base et les pièces INEO (remplace les données actuelles) :
python manage.py restore_compta backups/compta_ma_YYYYMMDD_HHMMSS.tar.gz --yes

# En déploiement Docker :
./deploy/backup.sh
./deploy/restore.sh backups/compta_YYYY-MM-DD_HHMM.tar.gz --yes`}
        </pre>
      </section>

      {st && st.last_backups.length > 0 && (
        <section className="card">
          <h3>Historique des téléchargements (journal d'audit)</h3>
          <table className="table">
            <thead>
              <tr><th>Date</th><th>Administrateur</th><th>Fichier</th><th>SHA-256 (base)</th></tr>
            </thead>
            <tbody>
              {st.last_backups.map((b, i) => (
                <tr key={i}>
                  <td>{b.at.slice(0, 19).replace("T", " ")}</td>
                  <td>{b.user || "—"}</td>
                  <td><code>{b.after?.filename ?? "—"}</code></td>
                  <td><code>{(b.after?.db_sha256 ?? "").slice(0, 16)}…</code></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
