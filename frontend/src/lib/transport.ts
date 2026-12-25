import { AuthError, checkAccess, requireAccess } from "./auth-session";
import { API_BASE_URL, ApiError, interrupt, pause, retryAfter, serviceState, timed, waitForService } from "./connection";

const routeControllers = new Map<string, AbortController>();

function normalizeRoute(path: string) {
  return path.replace(/\/+$/, "") || "/";
}

function getRouteSignal(routeKey: string): AbortSignal {
  let ctrl = routeControllers.get(routeKey);
  if (!ctrl || ctrl.signal.aborted) {
    ctrl = new AbortController();
    routeControllers.set(routeKey, ctrl);
  }
  return ctrl.signal;
}

export function cancelPageReads(keepRoute?: string) {
  const keep = keepRoute ? normalizeRoute(keepRoute) : undefined;
  for (const [key, ctrl] of routeControllers.entries()) {
    if (key !== keep) {
      ctrl.abort();
      routeControllers.delete(key);
    }
  }
}

function assertPayload(path: string, data: unknown) {
  const url = path.split("?")[0].slice("/api/v1".length);
  const invalid = () => { throw new ApiError("invalid"); };
  if (url.includes("/by-project/") && data === null) return;
  if (!data || typeof data !== "object") return invalid();
  if (/^\/(documents|references|projects|screenshots|repositories|citations|citations\/search)$|^\/versions\//.test(url)) {
    if (!Array.isArray(data)) return invalid();
    for (const row of data) {
      if (!row || typeof row !== "object") invalid();
      if (url === "/documents") {
        if (!row.draft_id || !["project_report","research_paper"].includes(row.workspace_type)
          || typeof row.title !== "string" || typeof row.status !== "string") invalid();
      } else if (url !== "/citations/search" && typeof row.id !== "string") invalid();
      if (url === "/projects" && (!Array.isArray(row.reference_ids) || !Array.isArray(row.supporting_docs)
        || typeof row.title !== "string")) invalid();
      if (url === "/references" && (!row.template_profile || !Array.isArray(row.page_previews)
        || typeof row.original_filename !== "string")) invalid();
      if (url === "/screenshots" && (typeof row.title !== "string" || !Array.isArray(row.headings)
        || !Array.isArray(row.ui_features))) invalid();
    }
    return;
  }
  if (Array.isArray(data)) invalid();
  const row = data as Record<string, unknown>;
  if (/^\/(reports|papers)\//.test(url)) {
    const parts = url.startsWith("/reports/") ? row.chapters : row.sections;
    if (!row.id || !row.project_id || typeof row.status !== "string" || !Array.isArray(parts)
      || parts.some(item => !item?.id || typeof item.content_markdown !== "string")) invalid();
    if (url.includes("/by-project/") ? row.project_id !== decodeURIComponent(url.split("/").pop()!)
      : row.id !== url.split("/").pop()) invalid();
  }
  if (url === "/usage" && ["tokens_used","token_budget","active_jobs","uploads_used","generations_used"]
    .some(field => typeof row[field] !== "number")) invalid();
  if (url === "/ai/status" && (!row.gemini || !row.openai)) invalid();
  if (url.endsWith("/preflight") && (!Array.isArray(row.warnings) || typeof row.ready !== "boolean")) invalid();
}

async function request<T>(path: string, init: RequestInit, ms: number,
                          decode: (response: Response) => Promise<T>, retry: boolean) {
  const access = requireAccess();
  const write = (init.method ?? "GET") !== "GET";
  const routeKey = typeof window !== "undefined" ? normalizeRoute(window.location.pathname) : "/";
  const routeSignal = getRouteSignal(routeKey);
  const signal = AbortSignal.any([...(init.signal ? [init.signal] : []), routeSignal]);
  if (write && serviceState() !== "ready") throw new ApiError("unavailable");
  for (let attempt = 0; ; attempt++) {
    await waitForService(signal);
    checkAccess(access, 0);
    try {
      const result = await timed(ms, signal, async current => {
        const response = await fetch(API_BASE_URL + path, {
          ...init, cache: "no-store", signal: current,
          headers: {
            ...(init.body && !(init.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
            ...(access.token ? { Authorization: "Bearer " + access.token } : {}),
          },
        });
        if (response.status === 401) checkAccess(access, 401);
        if (!response.ok) {
          let detail: string | undefined;
          const ct = response.headers.get("content-type") || "";
          if (ct.includes("application/json")) {
            try {
              const body = await response.clone().json();
              if (body && typeof body.detail === "string") detail = body.detail;
            } catch {
              // ignore malformed error body
            }
          }
          throw new ApiError("http", response.status, retryAfter(response.headers.get("Retry-After")),
            write && (response.status >= 500 || response.status === 408), detail);
        }
        return decode(response);
      }, write);
      checkAccess(access, 0);
      return result;
    } catch (err) {
      if (!(err instanceof ApiError) || !err.transient || signal.aborted) throw err;
      interrupt(err);
      if (write || !retry || attempt >= 1 || err.wait > 15000) throw err;
      await pause(Math.max(err.wait, 450 + Math.random() * 250), signal);
    }
  }
}

export function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const write = Boolean(init.method && init.method !== "GET");
  const read = !write && !path.includes("/exports/") && !path.includes("/citations/search")
    && !path.includes("/citations/verify-doi");
  return request(path, init, write ? 120000 : path.includes("/exports/") ? 60000 : 15000, async res => {
    if (res.status === 204 && write) return undefined as T;
    const data: T = await res.json();
    if (!write) assertPayload(path, data);
    else if (!data || typeof data !== "object") throw new ApiError("invalid", 0, 0, true);
    return data;
  }, read);
}

export async function readFile(path: string, download: boolean, signal?: AbortSignal) {
  return request(path, { signal }, download ? 120000 : 30000, async res => {
    const blob = await res.blob();
    if (!blob.size || /^(text\/html|application\/json)/i.test(blob.type)) throw new ApiError("invalid");
    return { blob, disposition: res.headers.get("content-disposition") ?? "" };
  }, !download);
}

export function uploadWithProgress<T>(path: string, body: FormData, progress?: (percent: number) => void) {
  return new Promise<T>((resolve, reject) => {
    if (serviceState() !== "ready") return reject(new ApiError("unavailable"));
    const access = requireAccess();
    const xhr = new XMLHttpRequest();
    xhr.open("POST", API_BASE_URL + path);
    xhr.timeout = 120000;
    if (access.token) xhr.setRequestHeader("Authorization", "Bearer " + access.token);
    const routeKey = typeof window !== "undefined" ? normalizeRoute(window.location.pathname) : "/";
    const signal = getRouteSignal(routeKey);
    const cancel = () => xhr.abort();
    signal.addEventListener("abort", cancel, { once: true });
    xhr.onloadend = () => signal.removeEventListener("abort", cancel);
    xhr.upload.onprogress = e => {
      if (e.lengthComputable) progress?.(Math.round(e.loaded * 100 / e.total));
    };
    const fail = (err: ApiError) => { interrupt(err); reject(err); };
    xhr.onabort = () => reject(new ApiError("cancelled", 0, 0, true));
    xhr.ontimeout = () => fail(new ApiError("timeout", 0, 0, true));
    xhr.onerror = () => fail(new ApiError("network", 0, 0, true));
    xhr.onload = () => {
      try {
        checkAccess(access, xhr.status === 401 ? 401 : 0);
        if (xhr.status < 200 || xhr.status >= 300) {
          return fail(new ApiError("http", xhr.status, retryAfter(xhr.getResponseHeader("Retry-After")),
            xhr.status >= 500 || xhr.status === 408));
        }
        const result = JSON.parse(xhr.responseText);
        if (!result || typeof result !== "object") throw new SyntaxError();
        resolve(result);
      } catch (err) {
        reject(err instanceof SyntaxError ? new ApiError("invalid", 0, 0, true) : err);
      }
    };
    xhr.send(body);
  });
}

export async function authRequest<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  try {
    if (serviceState() !== "ready" && path !== "/demo-logout") throw new AuthError(0);
    return await timed(15000, init.signal, async signal => {
      const res = await fetch(API_BASE_URL + "/api/v1/auth" + path, {
        ...init, signal, cache: "no-store",
        headers: {
          ...(init.body ? { "Content-Type": "application/json" } : {}),
          ...(token ? { Authorization: "Bearer " + token } : {}),
        },
      });
      if (!res.ok) {
        const error = new ApiError("http", res.status, retryAfter(res.headers.get("Retry-After")));
        interrupt(error);
        throw new AuthError(res.status);
      }
      return res.status === 204 ? undefined as T : await res.json() as T;
    });
  } catch (err) {
    if (err instanceof ApiError) interrupt(err);
    throw err instanceof AuthError ? err : new AuthError(0);
  }
}
