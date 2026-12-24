import { AuthError } from "./auth-session";

const configured = process.env.NEXT_PUBLIC_API_URL?.trim();
export const API_BASE_URL = (configured ?? "http://localhost:8002").replace(/\/$/, "");

export type ServiceState = "connecting" | "starting" | "ready" | "offline" | "recovering"
  | "unavailable" | "limited" | "configuration";

export const serviceText: Record<ServiceState, string> = {
  connecting: "Connecting to ScholarForge…",
  starting: "ScholarForge is starting. This can take a minute. We’ll keep trying.",
  ready: "Connected",
  offline: "You’re offline. We’ll reconnect when your network returns.",
  recovering: "Connection interrupted. Reconnecting…",
  unavailable: "ScholarForge is unavailable. Check your connection and try again.",
  limited: "Too many requests. Waiting before trying again.",
  configuration: "The service configuration is unavailable. Please try again or contact the owner.",
};

export class ApiError extends Error {
  constructor(public kind: "network" | "timeout" | "cancelled" | "invalid" | "http" | "unavailable",
              public status = 0, public wait = 0, uncertain = false, detail?: string) {
    super(detail && detail.trim() ? detail.trim().slice(0, 300)
      : uncertain ? "We couldn’t confirm this action. Check the saved result before trying again."
      : kind === "cancelled" ? "Request cancelled."
      : kind === "invalid" ? "The service returned incomplete data. Try again."
      : kind === "timeout" ? "The request took too long. Try again."
      : status === 429 ? (wait ? (wait >= 60_000
                                    ? "Request limit reached. Try again in " + Math.ceil(wait / 60_000) + " minutes."
                                    : "Too many requests. Try again in " + Math.ceil(wait / 1000) + " seconds.")
                                : "Request limit reached. Please try again later.")
      : status === 403 ? "You don’t have permission for this action."
      : status === 401 ? "Please sign in again."
      : status === 404 ? "This item is unavailable."
      : status === 413 ? "The file is too large."
      : status === 409 ? "The item changed. Check its current state and try again."
      : status === 422 || status === 400 ? "Check the submitted information and try again."
      : kind === "network" || kind === "unavailable" ? "Connection lost. Please try again."
      : "The service couldn’t complete the request. Try again.");
  }
  get transient() {
    return this.kind === "network" || this.kind === "timeout" || this.kind === "unavailable"
      || [408, 500, 502, 503, 504].includes(this.status)
      || (this.status === 429 && this.wait > 0 && this.wait <= 60_000);
  }
}

export function retryAfter(header: string | null) {
  if (!header) return 0;
  const ms = /^\d+$/.test(header) ? Number(header) * 1000 : Date.parse(header) - Date.now();
  return Number.isFinite(ms) ? Math.max(0, ms) : 0;
}

export function pause(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const stop = () => { clearTimeout(id); reject(new ApiError("cancelled")); };
    const id = setTimeout(() => {
      signal.removeEventListener("abort", stop);
      resolve();
    }, ms);
    if (signal.aborted) stop();
    else signal.addEventListener("abort", stop, { once: true });
  });
}

// Keep the deadline active through response body consumption, including streamed files.
export async function timed<T>(ms: number, parent: AbortSignal | null | undefined,
                               action: (signal: AbortSignal) => Promise<T>, write = false) {
  const timer = new AbortController();
  const id = setTimeout(() => timer.abort(), ms);
  const signal = parent ? AbortSignal.any([timer.signal, parent]) : timer.signal;
  try {
    signal.throwIfAborted();
    const result = await action(signal);
    signal.throwIfAborted();
    return result;
  } catch (err) {
    if (parent?.aborted) throw new ApiError("cancelled", 0, 0, write);
    if (timer.signal.aborted) throw new ApiError("timeout", 0, 0, write);
    if (err instanceof ApiError || err instanceof AuthError) throw err;
    throw new ApiError(err instanceof SyntaxError ? "invalid" : "network", 0, 0, write);
  } finally {
    clearTimeout(id);
  }
}

export interface PlatformInfo {
  platform: string;
  ready: boolean;
  version?: string;
  revision?: string | null;
  auth_mode?: string;
  persistence_mode?: "ephemeral_hosted" | "persistent_local" | "persistent_cloud";
  website_capture_enabled?: boolean;
}

let state: ServiceState = "connecting";
let info: PlatformInfo | null = null;
let controller: AbortController | null = null;
let retryAt = 0;
const listeners = new Set<() => void>();
export function subscribeService(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
export const serviceState = () => state;
export const platformInfo = () => info;
function publish(next: ServiceState) {
  state = next;
  listeners.forEach(listener => listener());
}

function validBase() {
  if (configured === "") return false;
  if (!API_BASE_URL) return configured === "/";
  if (/^\/(?!\/)/.test(API_BASE_URL)) return !/[\\?#]/.test(API_BASE_URL);
  try {
    const url = new URL(API_BASE_URL);
    return !url.username && !url.password && !url.hash && !url.search &&
      (url.protocol === "https:" || (url.protocol === "http:" && location.protocol !== "https:"));
  } catch { return false; }
}

async function probe(signal: AbortSignal, initial: boolean) {
  const end = Date.now() + 105_000;
  let attempt = 0;
  while (!signal.aborted && Date.now() < end) {
    const wait = retryAt - Date.now();
    if (wait > 0) {
      publish("limited");
      await pause(Math.min(wait, end - Date.now()), signal);
      continue;
    }
    try {
      await timed(Math.min(12000, end - Date.now()), signal, async s => {
        const res = await fetch(API_BASE_URL + "/api/v1/status", { signal: s, cache: "no-store" });
        if (!res.ok) throw new ApiError("http", res.status, retryAfter(res.headers.get("Retry-After")));
        if (!res.headers.get("content-type")?.includes("application/json")) throw new ApiError("network");
        const value = await res.json();
        if (value?.platform !== "ScholarForge AI" || value.ready !== true) throw new ApiError("invalid");
        info = value as PlatformInfo;
      });
      if (!signal.aborted && retryAt <= Date.now()) {
        publish("ready");
        return;
      }
    } catch (e) {
      if (signal.aborted) return;
      if (!(e instanceof ApiError) || (!e.transient && e.status !== 429)) {
        publish("configuration");
        return;
      }
      if (e.status === 429) retryAt = Date.now() + (e.wait || 5000);
      publish(e.status === 429 ? "limited" : initial ? "starting" : "recovering");
      const delay = Math.max(e.wait, Math.min(8000, 750 * 2 ** attempt++) + Math.random() * 250);
      await pause(Math.min(delay, end - Date.now()), signal);
    }
  }
  if (!signal.aborted) publish("unavailable");
}

export function connect(initial = false) {
  if (controller) return;
  if (!validBase()) return publish("configuration");
  if (!navigator.onLine) return publish("offline");
  const current = controller = new AbortController();
  publish(initial ? "connecting" : "recovering");
  void probe(current.signal, initial).catch(() => {
    if (!current.signal.aborted) publish("unavailable");
  }).finally(() => {
    if (controller === current) controller = null;
  });
}

export function disconnect() {
  controller?.abort();
  controller = null;
  publish("offline");
}

export function interrupt(error: ApiError) {
  if (error.status === 429 && error.wait > 0 && error.wait <= 60_000) {
    retryAt = Math.max(retryAt, Date.now() + error.wait);
  }
  if (state === "ready" && (error.kind === "network" || error.kind === "timeout"
      || [502, 503, 504].includes(error.status) || retryAt > Date.now())) connect();
}

export function waitForService(signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const check = () => {
      if (!signal.aborted && ["recovering", "limited", "starting", "connecting"].includes(state)) return;
      unsubscribe();
      signal.removeEventListener("abort", check);
      if (signal.aborted) reject(new ApiError("cancelled"));
      else if (state !== "ready") reject(new ApiError("unavailable"));
      else resolve();
    };
    const unsubscribe = subscribeService(check);
    signal.addEventListener("abort", check, { once: true });
    check();
  });
}
