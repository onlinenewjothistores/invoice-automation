/** Thin fetch wrapper for the FastAPI backend.
 * Each browser TAB has its own session token (sessionStorage), sent as "Authorization: Bearer", so the admin and
 * users can be signed in at the same time in different tabs of one browser. The HttpOnly cookie is only used by a
 * NEW tab to obtain its own session once (see authService.ensureTabSession). */
const TOKEN_KEY = "aia-tab-token";
const SIGNED_OUT_KEY = "aia-tab-signed-out";
const store = {
  get: (k: string) => { try { return sessionStorage.getItem(k); } catch { return null; } },
  set: (k: string, v: string | null) => { try { if (v === null) sessionStorage.removeItem(k); else sessionStorage.setItem(k, v); } catch { /* storage blocked */ } },
};
export const tabSession = {
  token: () => store.get(TOKEN_KEY),
  setToken: (t: string | null) => store.set(TOKEN_KEY, t),
  /** true after the person signed out in THIS tab: it must not silently pick up another tab's sign-in */
  signedOut: () => store.get(SIGNED_OUT_KEY) === "1",
  setSignedOut: (v: boolean) => store.set(SIGNED_OUT_KEY, v ? "1" : null),
};
const authHeaders = (h: Headers) => { const t = tabSession.token(); if (t) h.set("Authorization", `Bearer ${t}`); return h; };

export class ApiError extends Error {
  constructor(public status: number, message: string, public kind = "", public detail?: unknown) {
    super(message);
  }
}

type Listener = () => void;
const unauthorizedListeners = new Set<Listener>();
/** Called when a request that needed a session gets 401 (expired / revoked / deactivated). */
export const onUnauthorized = (fn: Listener) => {
  unauthorizedListeners.add(fn);
  return () => { unauthorizedListeners.delete(fn); };
};

export async function api<T>(path: string, init: RequestInit & { json?: unknown; skipAuthRedirect?: boolean } = {}): Promise<T> {
  const { json, skipAuthRedirect, headers, ...rest } = init;
  const h = authHeaders(new Headers(headers));
  if (json !== undefined) h.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      credentials: "same-origin",
      ...rest,
      headers: h,
      body: json !== undefined ? JSON.stringify(json) : rest.body,
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check that the application is running.", "Network error");
  }
  if (res.ok) return (res.headers.get("content-type")?.includes("json") ? res.json() : res.blob()) as Promise<T>;
  let message = res.statusText || "Request failed";
  let kind = "";
  let detail: unknown;
  try {
    const body = await res.json();
    message = body?.error?.message ?? message;
    kind = body?.error?.kind ?? "";
    detail = body?.error;
  } catch {
    /* non-JSON error body */
  }
  if (res.status === 401 && tabSession.token()) tabSession.setToken(null);      // this tab's session ended
  if (res.status === 401 && !skipAuthRedirect) unauthorizedListeners.forEach((fn) => fn());
  throw new ApiError(res.status, message, kind, detail);
}

/** Download or open a file from the API with THIS tab's sign-in (a plain link would use the browser-wide cookie,
 * which may belong to another account signed in on another tab). */
export async function openApiFile(url: string, opts: { download?: string | boolean; newTab?: boolean } = {}): Promise<void> {
  const res = await fetch(url, { credentials: "same-origin", headers: authHeaders(new Headers()) });
  if (!res.ok) {
    let message = res.statusText || "Could not open the file.";
    try { message = (await res.json())?.error?.message ?? message; } catch { /* not JSON */ }
    throw new ApiError(res.status, message);
  }
  const blob = await res.blob();
  const href = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = href;
  const cd = res.headers.get("content-disposition") ?? "";
  if (opts.download || /^\s*attachment/i.test(cd)) {
    // Same as a plain link: a file the server sends as an attachment is saved under its own name.
    const fromHeader = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd)?.[1];
    a.download = typeof opts.download === "string" ? opts.download : decodeURIComponent(fromHeader ?? "download");
  } else if (opts.newTab) {
    a.target = "_blank";
    a.rel = "noopener";
  }
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(href), 60_000);
}

/** Object URL of an API file fetched with this tab's sign-in (for an <iframe> preview). Revoke it when done. */
export async function apiFileObjectUrl(url: string): Promise<string> {
  const res = await fetch(url, { credentials: "same-origin", headers: authHeaders(new Headers()) });
  if (!res.ok) throw new ApiError(res.status, "Could not load the file.");
  return URL.createObjectURL(await res.blob());
}
