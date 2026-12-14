/** Only AuthProvider grants access. Requests retain their issuing session by reference. */
export interface Access {
  token: string | null;
  rejected: () => void;
}

let active: Access | null = null;

export function setAccess(access: Access | null) {
  active = access;
}

export function requireAccess(): Access {
  if (!active) throw new Error("Sign in to continue.");
  return active;
}

export function checkAccess(access: Access, status: number) {
  if (access !== active) throw new Error("The session has changed. Check your work before continuing.");
  if (status === 401) {
    active = null;
    access.rejected();
    throw new Error("Please sign in again. Check your work before trying again.");
  }
  if (status === 403) throw new Error("You don’t have permission for this action.");
}

export class AuthError extends Error {
  constructor(readonly status: number) {
    super(status === 429 ? "Too many attempts. Wait a minute and try again."
      : status === 403 ? "Access was denied. Check your sign-in details."
      : status === 401 ? "Please sign in again."
      : "Can’t reach the sign-in service. Try again.");
  }
}

export interface DemoCredentials {
  access_token: string;
  resume_token: string;
}

const key = "sf-demo-session";
let memory: DemoCredentials | null = null;
let restored = false;

export function readDemo(): DemoCredentials | null {
  if (restored) return memory;
  restored = true;
  try {
    sessionStorage.removeItem("sf-demo-token"); // pre-isolation tokens must never be reused
    const navigation = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
    if (window.opener && navigation?.type === "navigate") {
      sessionStorage.removeItem(key);
      return null;
    }
    const saved = JSON.parse(sessionStorage.getItem(key) ?? "null");
    if (typeof saved?.access_token === "string" && typeof saved.resume_token === "string"
        && /^[A-Za-z0-9_-]{43}$/.test(saved.resume_token)) {
      memory = saved;
    } else if (saved) {
      sessionStorage.removeItem(key);
    }
  } catch {
    // Restricted storage still allows an in-memory session.
  }
  return memory;
}

export function saveDemo(value: DemoCredentials | null): boolean {
  restored = true;
  memory = value;
  try {
    if (value) sessionStorage.setItem(key, JSON.stringify(value));
    else sessionStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}
