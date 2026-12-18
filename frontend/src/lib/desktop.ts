/**
 * Tauri 2.x desktop runtime helpers (connection configuration, health checks, standalone sidecar).
 *
 * Outside of Tauri (normal web browser), `isTauri()` returns false and none of the Tauri IPC
 * commands are invoked, so web deployments remain completely unaffected.
 */

export type ConnectionMode = "lan" | "cloud" | "standalone";

export interface DesktopConfig {
  mode: ConnectionMode;
  serverUrl?: string;
}

export interface HealthCheckResult {
  ok: boolean;
  status?: number;
  error?: string;
}

export interface SidecarStartResult {
  url: string;
  port: number;
  dbPath: string;
}

export interface DesktopPathsInfo {
  configPath: string;
  dataDir: string;
  dbPath: string;
}

export type LicenseStatus =
  | {
      status: "valid";
      until: string;
      daysRemaining: number;
      plan: string;
      modules: string[];
      companyName: string;
      licenseId: string;
      maxUsers: number;
    }
  | { status: "missing" }
  | { status: "expired"; until: string; plan: string; companyName: string }
  | { status: "invalid_signature"; reason: string };

export const WRITE_PERMISSIONS = new Set([
  "write",
  "validate",
  "close_period",
  "manage_master_data",
  "upload",
  "manage_users",
]);

export interface TauriHttpPart {
  name: string;
  filename?: string;
  contentType?: string;
  dataBase64?: string;
  text?: string;
}

export interface TauriHttpResponse {
  status: number;
  headers: Record<string, string>;
  bodyBase64: string;
}

interface TauriGlobal {
  core?: {
    invoke: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
  };
}

function getTauri(): TauriGlobal | null {
  if (typeof window === "undefined") return null;
  const t = (window as unknown as { __TAURI__?: TauriGlobal }).__TAURI__;
  return t && typeof t === "object" ? t : null;
}

/** Detect whether the SPA is running inside the Tauri desktop webview. */
export function isTauri(): boolean {
  return getTauri() !== null;
}

export async function tauriInvoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const t = getTauri();
  if (!t?.core?.invoke) {
    throw new Error("API Tauri indisponible dans cet environnement.");
  }
  return t.core.invoke<T>(cmd, args);
}

/**
 * Normalize and validate a user-entered LAN or Cloud server address.
 * - LAN accepts `http://` or `https://`, and defaults bare `host[:port]` to `http://`.
 * - Cloud requires `https://` (bare hostnames default to `https://`; plain `http://` is rejected).
 */
export function normalizeServerUrl(
  mode: "lan" | "cloud",
  raw: string,
): { ok: true; url: string } | { ok: false; error: string } {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { ok: false, error: "Veuillez saisir l'adresse du serveur." };
  }

  let candidate = trimmed;
  if (!/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(candidate)) {
    candidate = (mode === "cloud" ? "https://" : "http://") + candidate;
  }

  let parsed: URL;
  try {
    parsed = new URL(candidate);
  } catch {
    return { ok: false, error: "Adresse invalide. Exemple : http://192.168.1.50:8000 ou https://app.compta.ma" };
  }

  if (mode === "cloud" && parsed.protocol !== "https:") {
    return { ok: false, error: "Le mode Cloud nécessite une adresse HTTPS sécurisée (https://…)." };
  }
  if (mode === "lan" && parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { ok: false, error: "Protocole non pris en charge (utilisez http:// ou https://)." };
  }
  if (!parsed.hostname) {
    return { ok: false, error: "Nom d'hôte manquant dans l'adresse du serveur." };
  }

  const normalized = (parsed.origin + parsed.pathname).replace(/\/+$/, "");
  return { ok: true, url: normalized };
}

export async function loadDesktopConfig(): Promise<DesktopConfig | null> {
  return tauriInvoke<DesktopConfig | null>("load_connection_config");
}

export async function saveDesktopConfig(config: DesktopConfig): Promise<void> {
  await tauriInvoke<void>("save_connection_config", { config });
}

export async function checkServerHealth(baseUrl: string): Promise<HealthCheckResult> {
  return tauriInvoke<HealthCheckResult>("check_server_health", { baseUrl });
}

export async function startStandaloneSidecar(): Promise<SidecarStartResult> {
  return tauriInvoke<SidecarStartResult>("start_standalone_sidecar");
}

export async function stopStandaloneSidecar(): Promise<void> {
  await tauriInvoke<void>("stop_standalone_sidecar");
}

export async function getDesktopPaths(): Promise<DesktopPathsInfo> {
  return tauriInvoke<DesktopPathsInfo>("get_desktop_paths");
}

export async function getLicenseStatus(): Promise<LicenseStatus> {
  return tauriInvoke<LicenseStatus>("get_license_status");
}

export async function activateLicense(tokenText: string): Promise<LicenseStatus> {
  return tauriInvoke<LicenseStatus>("activate_license", { tokenText });
}
