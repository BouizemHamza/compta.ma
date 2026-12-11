export class ApiError extends Error {
  status: number;
  field: string | null;
  constructor(message: string, status: number, field: string | null = null) {
    super(message);
    this.status = status;
    this.field = field;
  }
}

function cookie(name: string): string {
  const m = document.cookie.split("; ").find((c) => c.startsWith(name + "="));
  return m ? decodeURIComponent(m.slice(name.length + 1)) : "";
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) { onUnauthorized = fn; }

export async function api<T>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = opts.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    headers["X-CSRFToken"] = cookie("csrftoken");
  }
  let res: Response;
  try {
    res = await fetch("/api" + path, {
      method, headers, credentials: "same-origin",
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    });
  } catch {
    throw new ApiError("Serveur injoignable. Vérifiez votre connexion.", 0);
  }
  let data: unknown = null;
  try { data = await res.json(); } catch { /* empty or non-JSON body */ }
  if (!res.ok) {
    const d = (data ?? {}) as { error?: string; field?: string | null };
    if (res.status === 401 && !path.startsWith("/auth/login")) onUnauthorized();
    throw new ApiError(d.error ?? `Erreur ${res.status}`, res.status, d.field ?? null);
  }
  return data as T;
}

export async function uploadFile<T>(path: string, file: File, fields: Record<string, string> = {}): Promise<T> {
  const fd = new FormData();
  fd.append("file", file);
  for (const [k, v] of Object.entries(fields)) if (v !== "") fd.append(k, v);
  let res: Response;
  try {
    res = await fetch("/api" + path, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": cookie("csrftoken"), Accept: "application/json" }, body: fd });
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
  const fd = new FormData();
  for (const f of files) fd.append("files", f);
  for (const [k, v] of Object.entries(fields)) if (v !== "") fd.append(k, v);
  let res: Response;
  try {
    res = await fetch("/api" + path, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": cookie("csrftoken"), Accept: "application/json" }, body: fd });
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
  const res = await fetch("/api" + path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRFToken": cookie("csrftoken") },
  });
  if (!res.ok) {
    let msg = `Erreur ${res.status}`;
    try { msg = ((await res.json()) as { error?: string }).error ?? msg; } catch { /* ignore */ }
    if (res.status === 401) onUnauthorized();
    throw new ApiError(msg, res.status);
  }
  const cd = res.headers.get("Content-Disposition") ?? "";
  const m = cd.match(/filename="([^"]+)"/);
  const filename = m ? m[1] : fallbackName;
  const sha256 = res.headers.get("X-Backup-SHA256") ?? "";
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return { filename, sha256 };
}
