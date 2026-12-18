import { isTauri, tauriInvoke, type TauriHttpPart, type TauriHttpResponse } from "./lib/desktop";

export class ApiError extends Error {
  status: number;
  field: string | null;
  constructor(message: string, status: number, field: string | null = null) {
    super(message);
    this.status = status;
    this.field = field;
  }
}

/**
 * Configurable API base URL.
 * - Default `""` preserves web-deployment behavior (`/api/...`, same-origin).
 * - In Tauri desktop mode, set at startup from persisted desktop config (`http://127.0.0.1:<port>`,
 *   LAN server URL, or Cloud HTTPS URL).
 */
let apiBase = "";
let cachedCsrfToken = "";
let licenseReadOnly = false;

export function setApiBase(baseUrl: string) {
  apiBase = baseUrl.trim().replace(/\/+$/, "");
  cachedCsrfToken = "";
}

export function setLicenseReadOnly(readOnly: boolean) {
  licenseReadOnly = readOnly;
}

export function isLicenseReadOnly(): boolean {
  return licenseReadOnly;
}

function assertWriteAllowed(path: string, method: string) {
  if (
    licenseReadOnly &&
    method !== "GET" &&
    !path.startsWith("/auth/") &&
    !path.startsWith("/licensing/")
  ) {
    throw new ApiError(
      "Licence expirée ou absente — mode lecture seule. Veuillez activer ou renouveler votre licence.",
      402,
    );
  }
}

export function getApiBase(): string {
  return apiBase;
}

export function apiUrl(path: string): string {
  return `${apiBase}/api${path}`;
}

function cookie(name: string): string {
  if (typeof document === "undefined") return "";
  const m = document.cookie.split("; ").find((c) => c.startsWith(name + "="));
  return m ? decodeURIComponent(m.slice(name.length + 1)) : "";
}

function csrfToken(): string {
  return cookie("csrftoken") || cachedCsrfToken;
}

function rememberCsrf(data: unknown) {
  if (data && typeof data === "object" && "csrf" in data) {
    const token = (data as { csrf?: unknown }).csrf;
    if (typeof token === "string" && token) cachedCsrfToken = token;
  }
}

function bytesToBase64(bytes: Uint8Array): string {
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

function base64ToBytes(b64: string): Uint8Array<ArrayBuffer> {
  const bin = atob(b64);
  const buf = new ArrayBuffer(bin.length);
  const out = new Uint8Array(buf);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function decodeJson(bytes: Uint8Array): unknown {
  if (!bytes.length) return null;
  try {
    return JSON.parse(new TextDecoder("utf-8").decode(bytes));
  } catch {
    return null;
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) { onUnauthorized = fn; }

async function desktopRequest(opts: {
  url: string;
  method: string;
  headers: Record<string, string>;
  jsonBody?: string;
  parts?: TauriHttpPart[];
}): Promise<{ status: number; ok: boolean; headers: Record<string, string>; bytes: Uint8Array<ArrayBuffer> }> {
  try {
    const res = await tauriInvoke<TauriHttpResponse>("desktop_http_request", {
      req: {
        url: opts.url,
        method: opts.method,
        headers: opts.headers,
        jsonBody: opts.jsonBody ?? null,
        parts: opts.parts ?? null,
      },
    });
    return {
      status: res.status,
      ok: res.status >= 200 && res.status < 300,
      headers: res.headers,
      bytes: base64ToBytes(res.bodyBase64),
    };
  } catch {
    throw new ApiError("Serveur injoignable. Vérifiez votre connexion.", 0);
  }
}

export async function api<T>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = opts.method ?? "GET";
  assertWriteAllowed(path, method);
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    headers["X-CSRFToken"] = csrfToken();
  }
  const url = apiUrl(path);
  const jsonBody = opts.body === undefined ? undefined : JSON.stringify(opts.body);

  if (isTauri() && apiBase) {
    const res = await desktopRequest({ url, method, headers, jsonBody });
    const data = decodeJson(res.bytes);
    rememberCsrf(data);
    if (!res.ok) {
      const d = (data ?? {}) as { error?: string; field?: string | null };
      if (res.status === 401 && !path.startsWith("/auth/login")) onUnauthorized();
      throw new ApiError(d.error ?? `Erreur ${res.status}`, res.status, d.field ?? null);
    }
    return data as T;
  }

  let res: Response;
  try {
    res = await fetch(url, {
      method, headers, credentials: apiBase ? "include" : "same-origin",
      body: jsonBody,
    });
  } catch {
    throw new ApiError("Serveur injoignable. Vérifiez votre connexion.", 0);
  }
  let data: unknown = null;
  try { data = await res.json(); } catch { /* empty or non-JSON body */ }
  rememberCsrf(data);
  if (!res.ok) {
    const d = (data ?? {}) as { error?: string; field?: string | null };
    if (res.status === 401 && !path.startsWith("/auth/login")) onUnauthorized();
    throw new ApiError(d.error ?? `Erreur ${res.status}`, res.status, d.field ?? null);
  }
  return data as T;
}

async function toMultipartParts(files: { field: string; file: File }[], fields: Record<string, string>): Promise<TauriHttpPart[]> {
  const parts: TauriHttpPart[] = [];
  for (const { field, file } of files) {
    const buf = new Uint8Array(await file.arrayBuffer());
    parts.push({
      name: field,
      filename: file.name,
      contentType: file.type || "application/octet-stream",
      dataBase64: bytesToBase64(buf),
    });
  }
  for (const [k, v] of Object.entries(fields)) {
    if (v !== "") parts.push({ name: k, text: v });
  }
  return parts;
}

export async function uploadFile<T>(path: string, file: File, fields: Record<string, string> = {}): Promise<T> {
  assertWriteAllowed(path, "POST");
  const url = apiUrl(path);
  if (isTauri() && apiBase) {
    const parts = await toMultipartParts([{ field: "file", file }], fields);
    const res = await desktopRequest({
      url,
      method: "POST",
      headers: { "X-CSRFToken": csrfToken(), Accept: "application/json" },
      parts,
    });
    const data = decodeJson(res.bytes);
    if (!res.ok) {
      const d = (data ?? {}) as { error?: string; field?: string | null };
      if (res.status === 401) onUnauthorized();
      throw new ApiError(d.error ?? `Erreur ${res.status}`, res.status, d.field ?? null);
    }
    return data as T;
  }

  const fd = new FormData();
  fd.append("file", file);
  for (const [k, v] of Object.entries(fields)) if (v !== "") fd.append(k, v);
  let res: Response;
  try {
    res = await fetch(url, { method: "POST", credentials: apiBase ? "include" : "same-origin", headers: { "X-CSRFToken": csrfToken(), Accept: "application/json" }, body: fd });
  } catch {
    throw new ApiError("Serveur injoignable. Vérifiez votre connexion.", 0);
  }
  let data: unknown = null;
  try { data = await res.json(); } catch { /* non-JSON body */ }
  if (!res.ok) {
    const d = (data ?? {}) as { error?: string; field?: string | null };
    if (res.status === 401) onUnauthorized();
    throw new ApiError(d.error ?? `Erreur ${res.status}`, res.status, d.field ?? null);
  }
  return data as T;
}

export async function uploadFiles<T>(path: string, files: File[], fields: Record<string, string> = {}): Promise<T> {
  assertWriteAllowed(path, "POST");
  const url = apiUrl(path);
  if (isTauri() && apiBase) {
    const parts = await toMultipartParts(files.map((file) => ({ field: "files", file })), fields);
    const res = await desktopRequest({
      url,
      method: "POST",
      headers: { "X-CSRFToken": csrfToken(), Accept: "application/json" },
      parts,
    });
    const data = decodeJson(res.bytes);
    if (!res.ok) {
      const d = (data ?? {}) as { error?: string; field?: string | null };
      if (res.status === 401) onUnauthorized();
      throw new ApiError(d.error ?? `Erreur ${res.status}`, res.status, d.field ?? null);
    }
    return data as T;
  }

  const fd = new FormData();
  for (const f of files) fd.append("files", f);
  for (const [k, v] of Object.entries(fields)) if (v !== "") fd.append(k, v);
  let res: Response;
  try {
    res = await fetch(url, { method: "POST", credentials: apiBase ? "include" : "same-origin", headers: { "X-CSRFToken": csrfToken(), Accept: "application/json" }, body: fd });
  } catch {
    throw new ApiError("Serveur injoignable. Vérifiez votre connexion.", 0);
  }
  let data: unknown = null;
  try { data = await res.json(); } catch { /* non-JSON body */ }
  if (!res.ok) {
    const d = (data ?? {}) as { error?: string; field?: string | null };
    if (res.status === 401) onUnauthorized();
    throw new ApiError(d.error ?? `Erreur ${res.status}`, res.status, d.field ?? null);
  }
  return data as T;
}

export const qs = (params: Record<string, string | number | undefined | null>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? "?" + s : "";
};

export async function downloadPost(path: string, fallbackName: string): Promise<{ filename: string; sha256: string }> {
  const url = apiUrl(path);
  let blob: Blob;
  let cd = "";
  let sha256 = "";

  if (isTauri() && apiBase) {
    const res = await desktopRequest({
      url,
      method: "POST",
      headers: { "X-CSRFToken": csrfToken() },
    });
    if (!res.ok) {
      const data = decodeJson(res.bytes) as { error?: string } | null;
      if (res.status === 401) onUnauthorized();
      throw new ApiError(data?.error ?? `Erreur ${res.status}`, res.status);
    }
    cd = res.headers["content-disposition"] ?? "";
    sha256 = res.headers["x-backup-sha256"] ?? "";
    blob = new Blob([res.bytes], { type: res.headers["content-type"] ?? "application/octet-stream" });
  } else {
    const res = await fetch(url, {
      method: "POST",
      credentials: apiBase ? "include" : "same-origin",
      headers: { "X-CSRFToken": csrfToken() },
    });
    if (!res.ok) {
      let msg = `Erreur ${res.status}`;
      try { msg = ((await res.json()) as { error?: string }).error ?? msg; } catch { /* ignore */ }
      if (res.status === 401) onUnauthorized();
      throw new ApiError(msg, res.status);
    }
    cd = res.headers.get("Content-Disposition") ?? "";
    sha256 = res.headers.get("X-Backup-SHA256") ?? "";
    blob = await res.blob();
  }

  const m = cd.match(/filename="([^"]+)"/);
  const filename = m ? m[1] : fallbackName;
  const objUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = objUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(objUrl);
  return { filename, sha256 };
}
