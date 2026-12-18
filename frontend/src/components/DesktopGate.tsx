import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { setApiBase, setLicenseReadOnly } from "../api";
import {
  checkServerHealth,
  getLicenseStatus,
  isTauri,
  loadDesktopConfig,
  startStandaloneSidecar,
  stopStandaloneSidecar,
  type DesktopConfig,
  type LicenseStatus,
} from "../lib/desktop";
import DesktopSetup from "../pages/DesktopSetup";

interface DesktopCtx {
  desktopMode: boolean;
  config: DesktopConfig | null;
  activeUrl: string;
  licenseStatus: LicenseStatus | null;
  licenseReadOnly: boolean;
  refreshLicense: () => Promise<void>;
  openSettings: () => void;
  applyConfig: (cfg: DesktopConfig) => Promise<void>;
}

const C = createContext<DesktopCtx>({
  desktopMode: false,
  config: null,
  activeUrl: "",
  licenseStatus: null,
  licenseReadOnly: false,
  refreshLicense: async () => {},
  openSettings: () => {},
  applyConfig: async () => {},
});

export const useDesktop = () => useContext(C);

type BootState =
  | { kind: "ready" }
  | { kind: "loading"; message: string }
  | { kind: "setup"; isFirstRun: boolean }
  | { kind: "sidecar_error"; error: string }
  | { kind: "unreachable"; address: string; error: string };

/**
 * Desktop bootstrap gate.
 * - Outside Tauri (`!isTauri()`): renders children immediately with zero overhead (web mode unchanged).
 * - Inside Tauri: loads persisted config from Tauri's app config dir, runs first-run wizard if absent,
 *   starts the standalone Django sidecar or checks LAN/Cloud `/health/`, sets the API base URL,
 *   and renders clear retry/settings screens on failure.
 */
export default function DesktopGate({ children }: { children: ReactNode }) {
  const desktop = isTauri();
  const [state, setState] = useState<BootState>(() =>
    desktop ? { kind: "loading", message: "Chargement de la configuration…" } : { kind: "ready" },
  );
  const [config, setConfig] = useState<DesktopConfig | null>(null);
  const [activeUrl, setActiveUrl] = useState("");
  const [licenseStatus, setLicenseStatus] = useState<LicenseStatus | null>(null);
  const [sessionEpoch, setSessionEpoch] = useState(0);

  const refreshLicenseForMode = useCallback(async (mode: DesktopConfig["mode"] | null) => {
    if (!desktop || !mode || mode === "cloud") {
      // Cloud mode enforces licensing server-side (Part C); skip desktop token UI/gating.
      setLicenseStatus(null);
      setLicenseReadOnly(false);
      return;
    }
    try {
      const st = await getLicenseStatus();
      setLicenseStatus(st);
      setLicenseReadOnly(st.status !== "valid");
    } catch {
      setLicenseStatus({ status: "missing" });
      setLicenseReadOnly(true);
    }
  }, [desktop]);

  const refreshLicense = useCallback(async () => {
    await refreshLicenseForMode(config?.mode ?? null);
  }, [config?.mode, refreshLicenseForMode]);

  const connectWith = useCallback(async (cfg: DesktopConfig) => {
    setConfig(cfg);
    if (cfg.mode === "standalone") {
      setState({ kind: "loading", message: "Démarrage du serveur local Compta.ma et vérification des migrations…" });
      try {
        const res = await startStandaloneSidecar();
        setApiBase(res.url);
        setActiveUrl(res.url);
        await refreshLicenseForMode("standalone");
        setSessionEpoch((n) => n + 1);
        setState({ kind: "ready" });
      } catch (err) {
        setApiBase("");
        setActiveUrl("");
        setState({
          kind: "sidecar_error",
          error: (err as Error).message || String(err) || "Échec inconnu lors du démarrage du serveur local.",
        });
      }
      return;
    }

    // Switching away from standalone: ensure any running local sidecar is stopped cleanly.
    await stopStandaloneSidecar().catch(() => {});
    const target = cfg.serverUrl ?? "";
    setState({ kind: "loading", message: `Connexion à ${target}…` });
    try {
      const health = await checkServerHealth(target);
      if (!health.ok) {
        setApiBase("");
        setActiveUrl("");
        setState({
          kind: "unreachable",
          address: target,
          error: health.error ?? "Le serveur n'a pas répondu correctement sur /health/.",
        });
        return;
      }
      setApiBase(target);
      setActiveUrl(target);
      await refreshLicenseForMode(cfg.mode);
      setSessionEpoch((n) => n + 1);
      setState({ kind: "ready" });
    } catch (err) {
      setApiBase("");
      setActiveUrl("");
      setState({
        kind: "unreachable",
        address: target,
        error: (err as Error).message || String(err),
      });
    }
  }, [refreshLicenseForMode]);

  const bootstrap = useCallback(async () => {
    if (!desktop) return;
    setState({ kind: "loading", message: "Chargement de la configuration…" });
    try {
      const saved = await loadDesktopConfig();
      if (!saved) {
        setConfig(null);
        setState({ kind: "setup", isFirstRun: true });
        return;
      }
      await connectWith(saved);
    } catch (err) {
      setState({
        kind: "sidecar_error",
        error: `Impossible de lire la configuration de bureau : ${(err as Error).message}`,
      });
    }
  }, [desktop, connectWith]);

  useEffect(() => {
    if (desktop) bootstrap();
  }, [desktop, bootstrap]);

  if (!desktop) {
    return <>{children}</>;
  }

  const openSettings = () => setState({ kind: "setup", isFirstRun: !config });

  if (state.kind === "loading") {
    return (
      <div className="center">
        <div className="card desktop-status-card" data-testid="desktop-loading">
          <h1>Compta.ma</h1>
          <p className="muted">{state.message}</p>
        </div>
      </div>
    );
  }

  if (state.kind === "setup") {
    return (
      <DesktopSetup
        initialConfig={config}
        isFirstRun={state.isFirstRun}
        onConfigured={connectWith}
        onCancel={config && activeUrl ? () => setState({ kind: "ready" }) : undefined}
      />
    );
  }

  if (state.kind === "sidecar_error") {
    return (
      <div className="center">
        <div className="card desktop-status-card" data-testid="desktop-sidecar-error">
          <h1>Impossible de démarrer le serveur local</h1>
          <p className="muted">
            Le serveur intégré Compta.ma (mode autonome) n'a pas pu démarrer.
          </p>
          <pre className="desktop-error-log" role="alert">{state.error}</pre>
          <div className="toolbar">
            <button type="button" className="primary" onClick={() => (config ? connectWith(config) : bootstrap())}>
              Réessayer
            </button>
            <button type="button" onClick={() => setState({ kind: "setup", isFirstRun: false })}>
              Modifier les paramètres de connexion
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (state.kind === "unreachable") {
    return (
      <div className="center">
        <div className="card desktop-status-card" data-testid="desktop-unreachable">
          <h1>Serveur injoignable</h1>
          <p className="muted">
            Impossible d'établir la connexion avec le serveur configuré :
          </p>
          <p><code>{state.address || "(adresse vide)"}</code></p>
          <div className="error" role="alert">{state.error}</div>
          <div className="toolbar">
            <button type="button" className="primary" onClick={() => (config ? connectWith(config) : bootstrap())}>
              Réessayer
            </button>
            <button type="button" onClick={() => setState({ kind: "setup", isFirstRun: false })}>
              Modifier les paramètres de connexion
            </button>
          </div>
        </div>
      </div>
    );
  }

  const licenseReadOnly =
    config?.mode !== "cloud" && licenseStatus !== null && licenseStatus.status !== "valid";

  return (
    <C.Provider value={{ desktopMode: true, config, activeUrl, licenseStatus, licenseReadOnly, refreshLicense, openSettings, applyConfig: connectWith }}>
      <div key={sessionEpoch}>{children}</div>
    </C.Provider>
  );
}
