/**
 * API client. The access token lives only in memory; the refresh token is an
 * httpOnly SameSite=Strict cookie, so it is never readable by page scripts.
 */
const BASE = "/api/v1";

let accessToken: string | null = null;
let campusId: number | null = null;
let refreshing: Promise<boolean> | null = null;
let onAuthLost: () => void = () => {};

export class ApiError extends Error {
  status: number;
  details: unknown;
  constructor(status: number, message: string, details?: unknown) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

export const tokenStore = {
  set(token: string | null) {
    accessToken = token;
  },
  get: () => accessToken,
  setCampus(id: number | null) {
    campusId = id;
    if (id) sessionStorage.setItem("sms.campus", String(id));
    else sessionStorage.removeItem("sms.campus");
  },
  campus: () => campusId ?? (Number(sessionStorage.getItem("sms.campus")) || null),
  onAuthLost(fn: () => void) {
    onAuthLost = fn;
  },
};

export async function refreshAccessToken(): Promise<boolean> {
  if (!refreshing) {
    refreshing = fetch(`${BASE}/auth/refresh`, { method: "POST", credentials: "same-origin" })
      .then(async (r) => {
        if (!r.ok) return false;
        const data = await r.json();
        accessToken = data.access_token;
        return true;
      })
      .catch(() => false)
      .finally(() => {
        setTimeout(() => (refreshing = null), 0);
      });
  }
  return refreshing;
}

function formatError(data: any, status: number): string {
  if (!data) return `Request failed (${status})`;
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail
      .map((e: any) => {
        const field = (e.loc || []).filter((x: any) => x !== "body").join(".");
        return field ? `${field}: ${e.msg}` : e.msg;
      })
      .join("\n");
  }
  return `Request failed (${status})`;
}

type Opts = { method?: string; body?: unknown; form?: FormData; raw?: boolean; signal?: AbortSignal };

export async function api<T = any>(path: string, opts: Opts = {}, retried = false): Promise<T> {
  const headers: Record<string, string> = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  const cid = tokenStore.campus();
  if (cid) headers["X-Campus-Id"] = String(cid);
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const res = await fetch(BASE + path, {
    method: opts.method ?? (body ? "POST" : "GET"),
    headers,
    body,
    credentials: "same-origin",
    signal: opts.signal,
  });
  if (res.status === 401 && !retried && !path.startsWith("/auth/")) {
    if (await refreshAccessToken()) return api<T>(path, opts, true);
    accessToken = null;
    onAuthLost();
  }
  if (!res.ok) {
    let data: any = null;
    try {
      data = await res.json();
    } catch {
      /* non-JSON error body */
    }
    // the server stopped work because the license is missing or ended: App shows the activation screen
    // (license_read_only: the license ended and only looking is allowed; the error says so)
    if (res.status === 402 && (data?.code === "license_required" || data?.code === "license_read_only"))
      window.dispatchEvent(new Event("sms:license-required"));
    throw new ApiError(res.status, formatError(data, res.status), data);
  }
  if (opts.raw) return res as unknown as T;
  if (res.status === 204) return undefined as T;
  return res.json();
}

/** Fetch a protected file (PDF/XLSX/image) and open or download it. */
export async function openFile(path: string, opts: { download?: string; body?: unknown } = {}) {
  const res = await api<Response>(path, { raw: true, body: opts.body });
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  if (opts.download) {
    const a = document.createElement("a");
    a.href = url;
    a.download = opts.download;
    a.click();
  } else {
    window.open(url, "_blank", "noopener");
  }
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export async function fetchBlobUrl(path: string): Promise<string | null> {
  try {
    const res = await api<Response>(path, { raw: true });
    return URL.createObjectURL(await res.blob());
  } catch {
    return null;
  }
}

export function idempotencyKey() {
  return (crypto.randomUUID?.() ?? `${Date.now()}${Math.random()}`).replace(/[^A-Za-z0-9]/g, "");
}
