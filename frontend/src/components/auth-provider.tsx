"use client";

import * as React from "react";
import { usePathname } from "next/navigation";
import type { Session } from "@supabase/supabase-js";
import { getSupabaseClient } from "@/lib/supabase/client";
import { AuthError, readDemo, saveDemo, setAccess } from "@/lib/auth-session";
import {
  claimInvite, createDemoSession, getAuthConfig, logoutDemo, validateInviteCode, verifySession,
  type AuthConfigResponse,
} from "@/lib/api";
import { connect, disconnect, serviceState, serviceText, subscribeService, waitForService } from "@/lib/connection";
import { LoginPanel } from "./login-panel";
import { clearUnsavedBriefCache } from "./shared/project-brief-panel";

type Mode = AuthConfigResponse["mode"];
type Identity = Awaited<ReturnType<typeof verifySession>>;
type State = {
  status: "loading" | "ready" | "locked" | "offline";
  mode?: Mode;
  user?: Identity;
  message?: string;
};
interface Auth extends State {
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string, inviteCode: string) => Promise<void>;
  signOut: () => Promise<void>;
  retry: () => void;
}

const AuthContext = React.createContext<Auth | null>(null);
const initial: State = { status: "loading" };
const expired = "Your session ended. Sign in again to continue. Check your work before resubmitting.";

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = React.useState<State>(initial);
  const [memoryOnly, setMemoryOnly] = React.useState(false);
  const [attempt, setAttempt] = React.useState(0);
  const version = React.useRef(0);
  const timer = React.useRef<number | undefined>(undefined);
  const wasServiceDown = React.useRef(serviceState() !== "ready");
  const pathname = usePathname();

  // All asynchronous decisions belong to one epoch. Never install a late session.
  const begin = React.useCallback(() => {
    window.clearTimeout(timer.current);
    setAccess(null);
    return ++version.current;
  }, []);

  const lock = React.useCallback((mode: Mode, message?: string) => {
    begin();
    clearUnsavedBriefCache();
    if (mode === "local") {
      setState(prev => ({ ...prev, status: "offline", mode }));
      return;
    }
    if (mode === "demo") {
      const saved = readDemo();
      if (saved) saveDemo({ ...saved, access_token: "" });
    }
    setState(prev => ({ status: "locked", mode, message, user: prev.mode === mode ? prev.user : undefined }));
  }, [begin]);

  const accept = React.useCallback(async (epoch: number, mode: Mode, token?: string) => {
    try {
      if (mode === "supabase" && token) {
        let pendingInvite = "";
        try {
          pendingInvite = window.sessionStorage.getItem("sf-pending-invite") || "";
        } catch {
          pendingInvite = "";
        }
        if (pendingInvite) {
          try {
            await claimInvite(pendingInvite, token);
            try {
              window.sessionStorage.removeItem("sf-pending-invite");
            } catch {
              // ignore storage errors
            }
          } catch {
            // Fall through to verifySession so 403 surfaces cleanly if invite is invalid
          }
        }
      }
      const user = await verifySession(token);
      if (epoch !== version.current) return;
      if (!user.id) throw new AuthError(0);
      const reject = () => {
        if (epoch === version.current) lock(mode, expired);
      };
      if (mode === "demo" && token) {
        const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
        if (payload.sub !== user.id || !Number.isFinite(payload.exp)) throw new AuthError(401);
        timer.current = window.setTimeout(reject, Math.max(0, payload.exp * 1000 - Date.now()));
      }
      setAccess({ token: token ?? null, rejected: reject });
      setState({ status: "ready", user, mode });
    } catch (error) {
      if (version.current !== epoch) return;
      if (error instanceof AuthError && (error.status === 401 || error.status === 403)) {
        lock(mode, error.status === 401 ? expired : "Your account does not have workspace access.");
      } else {
        setState(prev => ({ ...prev, status: "offline", mode }));
      }
    }
  }, [lock]);

  React.useEffect(() => {
    connect(true);
    const onOnline = () => connect();
    const onOffline = () => disconnect();
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  React.useEffect(() => {
    const epoch = begin();
    const initAbort = new AbortController();
    let stop: (() => void) | undefined;
    let disposed = false;
    async function initialize() {
      try {
        await waitForService(initAbort.signal);
        if (epoch !== version.current) return;
        const config = await getAuthConfig();
        if (epoch !== version.current) return;
        const { mode } = config;
        if (mode === "local" && config.dev_bypass_active) {
          await accept(epoch, mode);
        } else if (mode === "demo" && config.demo_access_enabled) {
          const saved = readDemo();
          if (saved?.access_token) await accept(epoch, mode, saved.access_token);
          else lock(mode, saved ? expired : undefined);
        } else if (mode === "supabase" && config.supabase_configured) {
          const cloud = getSupabaseClient();
          if (!cloud) throw new AuthError(0);
          // INITIAL_SESSION follows SDK restoration, including any required refresh.
          // Do not race getSession() against this subscription.
          timer.current = window.setTimeout(() => {
            if (epoch === version.current) setState({ status: "offline", mode });
          }, 20000);
          let last: string | undefined;
          const { data } = cloud.auth.onAuthStateChange((event, session: Session | null) => {
            if (disposed) return;
            if (event === "INITIAL_SESSION" && epoch !== version.current) return;
            if (!session) {
              last = undefined;
              begin();
              setState({ status: "locked", mode });
              return;
            }
            if (last === session.access_token && event !== "SIGNED_IN") return;
            last = session.access_token;
            const current = begin();
            setState(prev => ({ ...prev, mode, status: "loading" }));
            void accept(current, mode, session.access_token);
          });
          stop = () => data.subscription.unsubscribe();
        } else throw new AuthError(0);
      } catch {
        if (epoch === version.current && !initAbort.signal.aborted) {
          const svc = serviceState();
          setState(prev => ({
            ...prev,
            status: "offline",
            message: svc !== "ready" ? serviceText[svc] : undefined,
          }));
        }
      }
    }
    const unsubSvc = subscribeService(() => {
      if (epoch !== version.current) return;
      const svc = serviceState();
      if (svc === "starting" || svc === "offline" || svc === "unavailable" || svc === "configuration") {
        wasServiceDown.current = true;
      } else if (svc === "ready" && wasServiceDown.current) {
        wasServiceDown.current = false;
        setState(prev => (prev.status === "offline" ? { ...prev, status: "loading", message: undefined } : prev));
        setAttempt(n => n + 1);
      }
    });
    void initialize();
    return () => {
      disposed = true;
      initAbort.abort();
      unsubSvc();
      stop?.();
      begin();
    };
  }, [attempt, accept, begin, lock]);

  const retry = () => {
    begin();
    setState(prev => ({ ...prev, status: "loading", message: undefined }));
    if (serviceState() !== "ready") connect(true);
    setAttempt(n => n + 1);
  };

  const signIn = async (email: string, password: string) => {
    if (state.mode === "demo") {
      const epoch = begin();
      try {
        const credentials = await createDemoSession(password, readDemo()?.resume_token);
        if (epoch !== version.current) return;
        setMemoryOnly(!saveDemo(credentials));
        await accept(epoch, "demo", credentials.access_token);
      } catch (error) {
        if (epoch !== version.current) return;
        if (error instanceof AuthError && error.status === 401) {
          saveDemo(null);
          setState({ mode: "demo", status: "locked",
            message: "This temporary workspace has expired or reset. Sign in to start a new workspace." });
          return;
        }
        if (error instanceof AuthError && error.status === 403) throw new Error("Incorrect demo passcode.");
        throw error instanceof AuthError ? error : new AuthError(0);
      }
      return;
    }
    const result = await getSupabaseClient()?.auth.signInWithPassword({ email, password });
    if (!result || result.error) throw new Error("Sign-in failed. Check your email and password.");
  };

  const signUp = async (email: string, password: string, invite: string) => {
    await validateInviteCode(invite);
    const trimmedInvite = invite.trim();
    try {
      window.sessionStorage.setItem("sf-pending-invite", trimmedInvite);
    } catch {
      // ignore storage errors
    }
    const result = await getSupabaseClient()?.auth.signUp({ email, password });
    if (!result || result.error) throw new Error("Unable to register. Check your details.");
    const token = result.data?.session?.access_token;
    if (token && trimmedInvite) {
      await claimInvite(trimmedInvite, token);
      try {
        window.sessionStorage.removeItem("sf-pending-invite");
      } catch {
        // ignore storage errors
      }
    }
  };

  const signOut = async () => {
    const mode = state.mode;
    const token = mode === "demo" ? readDemo()?.access_token : undefined;
    begin();
    saveDemo(null);
    clearUnsavedBriefCache();
    try {
      for (let i = sessionStorage.length - 1; i >= 0; i--) {
        const k = sessionStorage.key(i);
        if (k && (k.startsWith("sf-brief:") || k.startsWith("sf-draft:"))) {
          sessionStorage.removeItem(k);
        }
      }
    } catch {
      // ignore storage errors
    }
    setState({ mode, status: "locked" });
    try {
      if (token) await logoutDemo(token);
      if (mode === "supabase") {
        const result = await getSupabaseClient()?.auth.signOut({ scope: "local" });
        if (result?.error) throw result.error;
      }
    } catch {
      setState(prev => prev.status === "locked" ? {
        ...prev, message: "Sign-out could not be confirmed. Close this tab before leaving.",
      } : prev);
    }
  };

  const ready = state.status === "ready";
  const login = pathname === "/login";
  return (
    <AuthContext.Provider value={{ ...state, signIn, signUp, signOut, retry }}>
      {!ready && <LoginPanel />}
      {ready && state.mode === "demo" && memoryOnly && (
        <p role="alert" className="relative z-[1] text-center text-xs p-2">
          Browser storage is blocked. Refreshing or closing this tab will end access to your work.
        </p>
      )}
      {/* Preserve the current edit buffer behind the lock only for this owner.
          Explicit logout unmounts it. A different owner always gets a new tree. */}
      {state.user && (!login || ready) ? (
        <div key={state.mode + "/" + state.user.id} hidden={!ready} inert={!ready}>
          {children}
        </div>
      ) : null}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const auth = React.useContext(AuthContext);
  if (!auth) throw new Error("Missing authentication provider");
  return auth;
}
