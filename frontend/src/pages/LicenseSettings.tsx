import { FormEvent, useState } from "react";
import { useDesktop } from "../components/DesktopGate";
import { activateLicense, isTauri } from "../lib/desktop";

function fmtDate(iso: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("fr-MA", { year: "numeric", month: "long", day: "numeric" });
}

export default function LicenseSettings() {
  const { desktopMode, config, licenseStatus, refreshLicense } = useDesktop();
  const [tokenText, setTokenText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");

  // Cloud mode skips local license UI completely (enforced server-side).
  if (!isTauri() || !desktopMode || config?.mode === "cloud") {
    return (
      <div className="card">
        <h2>Licence</h2>
        <p className="muted">
          {config?.mode === "cloud"
            ? "En mode Cloud, votre abonnement est géré automatiquement côté serveur."
            : "La gestion locale des jetons de licence est réservée aux installations de bureau Autonome (Standalone) et Serveur LAN."}
        </p>
      </div>
    );
  }

  async function onActivate(e: FormEvent) {
    e.preventDefault();
    setError("");
    setOkMsg("");
    setBusy(true);
    try {
      await activateLicense(tokenText);
      await refreshLicense();
      setTokenText("");
      setOkMsg("Licence activée avec succès. Tous les droits d'écriture sont rétablis.");
    } catch (err) {
      setError((err as Error).message || "Impossible d'activer ce jeton de licence.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div data-testid="license-settings-page">
      <h2>Licence Compta.ma</h2>

      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Statut actuel</h3>
        {!licenseStatus || licenseStatus.status === "missing" ? (
          <div>
            <span className="badge danger">Absente</span>
            <p className="muted" style={{ marginTop: 8 }}>
              Aucune licence active n'est enregistrée sur ce poste. Vos données restent consultables en <strong>lecture seule</strong>, mais la création et la modification sont désactivées jusqu'à l'activation d'une licence.
            </p>
          </div>
        ) : licenseStatus.status === "valid" ? (
          <div className="lic-summary" data-testid="license-valid-card">
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 10 }}>
              <span className="badge ok">Active</span>
              <strong>{licenseStatus.companyName}</strong>
              <span className="badge">{licenseStatus.plan}</span>
            </div>
            <div className="lic-grid">
              <div><span className="muted small">Valable jusqu'au</span><div><strong>{fmtDate(licenseStatus.until)}</strong></div></div>
              <div><span className="muted small">Jours restants</span><div><strong>{licenseStatus.daysRemaining} jour(s)</strong></div></div>
              <div><span className="muted small">Utilisateurs (indicatif)</span><div><strong>{licenseStatus.maxUsers}</strong></div></div>
              <div><span className="muted small">Identifiant</span><div><code>{licenseStatus.licenseId}</code></div></div>
            </div>
            <div style={{ marginTop: 10 }}>
              <span className="muted small">Modules inclus : </span>
              {licenseStatus.modules.map((m) => (
                <span key={m} className="badge" style={{ marginInlineEnd: 6 }}>{m}</span>
              ))}
            </div>
          </div>
        ) : licenseStatus.status === "expired" ? (
          <div>
            <span className="badge danger">Expirée</span>
            <p className="muted" style={{ marginTop: 8 }}>
              Licence expirée le <strong>{fmtDate(licenseStatus.until)}</strong> ({licenseStatus.companyName} · {licenseStatus.plan}). L'application fonctionne en <strong>lecture seule</strong> jusqu'au renouvellement.
            </p>
          </div>
        ) : (
          <div>
            <span className="badge danger">Signature invalide</span>
            <p className="error" role="alert" style={{ marginTop: 8 }}>
              {licenseStatus.reason}
            </p>
          </div>
        )}
      </div>

      <form className="card" onSubmit={onActivate} data-testid="license-activate-form">
        <h3>Activer ou renouveler avec un jeton de licence</h3>
        <p className="muted small">
          Collez ci-dessous le jeton JSON signé (<code>{"{\"payload\": ..., \"signature\": ...}"}</code>) fourni par Compta.ma.
          Si votre poste dispose d'un accès Internet, le renouvellement s'effectue également automatiquement en arrière-plan à moins de 7 jours de l'échéance.
        </p>
        <label style={{ marginTop: 8 }}>
          Jeton de licence (JSON)
          <textarea
            rows={7}
            value={tokenText}
            onChange={(e) => setTokenText(e.target.value)}
            placeholder='{"payload": {...}, "signature": "..."}'
            required
            disabled={busy}
            data-testid="license-token-input"
            style={{ fontFamily: "ui-monospace, SFMono-Regular, Consolas, monospace", fontSize: 12 }}
          />
        </label>
        {okMsg && <div className="info" role="status">{okMsg}</div>}
        {error && <div className="error" role="alert" data-testid="license-error">{error}</div>}
        <div className="toolbar">
          <button type="submit" className="primary" disabled={busy || !tokenText.trim()} data-testid="license-activate-submit">
            {busy ? "Vérification…" : "Activer la licence"}
          </button>
        </div>
      </form>
    </div>
  );
}
