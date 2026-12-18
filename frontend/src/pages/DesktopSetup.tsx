import { FormEvent, useEffect, useState } from "react";
import {
  checkServerHealth,
  getDesktopPaths,
  isTauri,
  normalizeServerUrl,
  saveDesktopConfig,
  type ConnectionMode,
  type DesktopConfig,
  type DesktopPathsInfo,
} from "../lib/desktop";

interface Props {
  initialConfig?: DesktopConfig | null;
  isFirstRun?: boolean;
  onConfigured: (config: DesktopConfig) => Promise<void> | void;
  onCancel?: () => void;
}

const MODES: { id: ConnectionMode; title: string; subtitle: string; badge: string }[] = [
  {
    id: "lan",
    title: "Serveur réseau local (LAN)",
    subtitle: "Se connecter à un serveur Django installé sur votre réseau de bureau (ex. http://192.168.1.50:8000). Aucun accès Internet requis.",
    badge: "Cabinet / Multi-postes",
  },
  {
    id: "cloud",
    title: "Cloud hébergé",
    subtitle: "Se connecter à une instance Compta.ma hébergée en HTTPS (ex. https://app.compta.ma). Connexion Internet requise.",
    badge: "HTTPS / À distance",
  },
  {
    id: "standalone",
    title: "Autonome (Standalone)",
    subtitle: "Exécute le serveur Django et la base SQLite directement sur cet ordinateur. Aucun serveur séparé, aucun Internet, aucun Docker.",
    badge: "Monoposte local",
  },
];

export default function DesktopSetup({ initialConfig, isFirstRun = false, onConfigured, onCancel }: Props) {
  const [mode, setMode] = useState<ConnectionMode>(initialConfig?.mode ?? "standalone");
  const [serverUrl, setServerUrl] = useState(initialConfig?.serverUrl ?? "");
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [error, setError] = useState("");
  const [paths, setPaths] = useState<DesktopPathsInfo | null>(null);

  useEffect(() => {
    if (!isTauri()) return;
    getDesktopPaths().then(setPaths).catch(() => {});
  }, []);

  if (!isTauri()) {
    return (
      <div className="card">
        <h2>Connexion serveur</h2>
        <p className="muted">
          Ces paramètres sont réservés à l'application de bureau Compta.ma (Tauri). Dans le navigateur web, l'application communique directement avec le serveur d'origine.
        </p>
      </div>
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setStatusMsg("");

    let nextConfig: DesktopConfig;
    if (mode === "standalone") {
      nextConfig = { mode: "standalone" };
    } else {
      const normalized = normalizeServerUrl(mode, serverUrl);
      if (!normalized.ok) {
        setError(normalized.error);
        return;
      }
      setBusy(true);
      setStatusMsg(`Vérification de l'accès à ${normalized.url}/health/…`);
      try {
        const health = await checkServerHealth(normalized.url);
        if (!health.ok) {
          setError(`Impossible de joindre le serveur (${normalized.url}) : ${health.error ?? "réponse invalide."}`);
          setStatusMsg("");
          setBusy(false);
          return;
        }
      } catch (err) {
        setError(`Impossible de joindre le serveur (${normalized.url}) : ${(err as Error).message}`);
        setStatusMsg("");
        setBusy(false);
        return;
      }
      nextConfig = { mode, serverUrl: normalized.url };
    }

    setBusy(true);
    setStatusMsg(mode === "standalone" ? "Enregistrement et démarrage du serveur local…" : "Enregistrement de la configuration…");
    try {
      await saveDesktopConfig(nextConfig);
      // Local Ed25519 license verification runs in DesktopGate for Standalone/LAN (skipped in Cloud).
      // Users can activate/renew at any time via Paramètres > Licence (/parametres/licence).
      await onConfigured(nextConfig);
    } catch (err) {
      setError((err as Error).message || "Erreur lors de l'enregistrement de la configuration.");
      setStatusMsg("");
    } finally {
      setBusy(false);
    }
  }

  const content = (
    <form className="card desktop-wizard" onSubmit={handleSubmit} data-testid="desktop-setup-form">
      <div className="desktop-wizard-head">
        <h1>{isFirstRun ? "Configuration initiale — Compta.ma" : "Paramètres de connexion"}</h1>
        <p className="muted">
          {isFirstRun
            ? "Choisissez comment cette application de bureau doit se connecter à votre serveur Compta.ma. Vous pourrez modifier ce choix à tout moment dans Paramètres."
            : "Modifiez le mode de déploiement ou l'adresse du serveur Compta.ma."}
        </p>
      </div>

      <div className="mode-grid" role="radiogroup" aria-label="Mode de connexion">
        {MODES.map((m) => (
          <label key={m.id} className={"mode-card" + (mode === m.id ? " selected" : "")} data-testid={`mode-${m.id}`}>
            <input
              type="radio"
              name="desktop-mode"
              value={m.id}
              checked={mode === m.id}
              onChange={() => { setMode(m.id); setError(""); setStatusMsg(""); }}
              disabled={busy}
            />
            <div className="mode-card-body">
              <div className="mode-card-top">
                <strong>{m.title}</strong>
                <span className="badge">{m.badge}</span>
              </div>
              <p className="muted small" style={{ margin: "4px 0 0" }}>{m.subtitle}</p>
            </div>
          </label>
        ))}
      </div>

      {(mode === "lan" || mode === "cloud") && (
        <div className="desktop-url-box">
          <label>
            {mode === "lan" ? "Adresse du serveur LAN (hôte:port ou URL)" : "URL du serveur Cloud (HTTPS)"}
            <input
              type="text"
              value={serverUrl}
              onChange={(e) => setServerUrl(e.target.value)}
              placeholder={mode === "lan" ? "http://192.168.1.50:8000" : "https://app.compta.ma"}
              required
              disabled={busy}
              data-testid="desktop-server-url"
            />
          </label>
          <p className="muted small" style={{ margin: "6px 0 0" }}>
            L'application testera automatiquement <code>/health/</code> avant d'enregistrer.
          </p>
        </div>
      )}

      {mode === "standalone" && (
        <div className="desktop-standalone-note">
          <strong>Base de données locale SQLite</strong>
          <p className="muted small" style={{ margin: "4px 0 0" }}>
            Les données comptables et pièces jointes sont stockées dans votre dossier applicatif utilisateur (conservées lors des mises à jour et réinstallations).
            {paths && <> Emplacement : <code>{paths.dbPath}</code></>}
          </p>
        </div>
      )}

      {statusMsg && <div className="info" role="status">{statusMsg}</div>}
      {error && <div className="error" role="alert" data-testid="desktop-setup-error">{error}</div>}

      <div className="toolbar" style={{ marginTop: 14 }}>
        <button type="submit" className="primary" disabled={busy} data-testid="desktop-setup-submit">
          {busy
            ? "Connexion en cours…"
            : mode === "standalone"
              ? "Démarrer en mode autonome"
              : "Tester et enregistrer"}
        </button>
        {onCancel && !isFirstRun && (
          <button type="button" onClick={onCancel} disabled={busy}>Annuler</button>
        )}
      </div>

      {paths && (
        <p className="muted small" style={{ marginTop: 12, marginBottom: 0 }}>
          Fichier de configuration : <code>{paths.configPath}</code>
        </p>
      )}
    </form>
  );

  return isFirstRun ? <div className="center">{content}</div> : content;
}
