"use client";

import * as React from "react";
import { useAuth } from "@/components/auth-provider";
import { Kicker } from "@/components/ui";
import { platformInfo, serviceState, serviceText, subscribeService } from "@/lib/connection";

export function LoginPanel() {
  const { mode: profile, guestAccess, status, message, retry, signIn, signUp, signOut, user } = useAuth();
  const svc = React.useSyncExternalStore(subscribeService, serviceState, () => "connecting" as const);
  const [mode, setMode] = React.useState<"signin" | "signup">("signin");
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [inviteCode, setInviteCode] = React.useState("");
  const [err, setErr] = React.useState<string | null>(null);
  const [msg, setMsg] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const demo = profile === "demo";
  const persistentCloud = platformInfo()?.persistence_mode === "persistent_cloud";

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setErr(null);
    setMsg(null);
    setBusy(true);
    try {
      if (demo || mode === "signin") await signIn(email, password);
      else {
        await signUp(email, password, inviteCode);
        setMsg("Registration submitted. Check your email to continue.");
      }
    } catch (error) {
      setErr(demo && error instanceof Error ? error.message :
        "Sign-in failed. Check your details or try again later.");
    } finally {
      setPassword("");
      setBusy(false);
    }
  };

  return (
    <div className="relative z-[1] flex min-h-screen items-center justify-center px-4 py-12">
      <div className="card w-full max-w-md space-y-5 p-7">
        <div>
          <Kicker>ScholarForge AI · Private Beta</Kicker>
          <h1 className="display mt-3 text-[30px]">
            {mode === "signin" ? "Sign in" : "Create account"}
          </h1>
          <p className="mt-1.5 text-xs text-dim" role="status">
            {status === "loading" ? (svc !== "ready" ? serviceText[svc] : "Connecting to ScholarForge… This may take a minute.")
              : status === "offline" ? (svc !== "ready" ? serviceText[svc] : (message || "Can’t connect to the sign-in service. Check your connection and try again."))
              : message || (demo ? (persistentCloud
                  ? "Isolated guest workspace with persistent cloud storage for projects and uploads."
                  : "Use sample data only. This temporary workspace can reset at any time.")
                : "Access your academic manuscripts, citations, and exports.")}
          </p>
        </div>
        {status === "offline" ? (
          <button type="button" className="btn btn-primary w-full" onClick={retry}>Try again</button>
        ) : status === "loading" ? null : demo && guestAccess ? (
          <div className="space-y-3">
            <p className="text-xs text-dim">
              {persistentCloud
                ? "This public demonstration uses an isolated guest workspace backed by persistent cloud storage."
                : "This public demonstration uses an isolated temporary guest workspace. Download your exported documents before leaving."}
            </p>
            {err && <p role="alert" className="text-xs" style={{ color: "var(--warn)" }}>{err}</p>}
            <button type="button" disabled={busy} className="btn btn-primary w-full" onClick={() => {
              setErr(null);
              setBusy(true);
              void signIn("", "").catch((error) => {
                setErr(error instanceof Error ? error.message : "Could not start guest session.");
              }).finally(() => setBusy(false));
            }}>
              {busy ? "Starting workspace…" : "Start New Guest Session"}
            </button>
          </div>
        ) : demo ? (
          <form onSubmit={handleSubmit} className="space-y-3">
            <p className="text-xs text-dim">
              Enter the demo passcode. Use this tab to resume after four hours, for up to one day.
              Closing it or signing out ends access. Download your work before leaving.
            </p>
            <input className="input" type="password" required maxLength={128}
              placeholder="Demo access passcode" value={password}
              onChange={(e) => setPassword(e.target.value)} />
            {err && <p role="alert" className="text-xs" style={{ color: "var(--warn)" }}>{err}</p>}
            <button type="submit" disabled={busy} className="btn btn-primary w-full">
              {busy ? "Verifying…" : "Unlock Demo Session"}
            </button>
          </form>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-3">
            <div className="flex gap-2">
              <button
                type="button"
                className={`btn btn-sm flex-1 ${mode === "signin" ? "btn-primary" : "btn-outline"}`}
                onClick={() => setMode("signin")}
              >
                Sign In
              </button>
              <button
                type="button"
                className={`btn btn-sm flex-1 ${mode === "signup" ? "btn-primary" : "btn-outline"}`}
                onClick={() => setMode("signup")}
              >
                Register
              </button>
            </div>
            <input
              className="input"
              type="email"
              required
              placeholder="Email address"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <input
              className="input"
              type="password"
              required
              placeholder="Password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {mode === "signup" ? (
              <input
                className="input"
                type="text"
                required
                placeholder="Beta invite code"
                value={inviteCode}
                onChange={(e) => setInviteCode(e.target.value)}
              />
            ) : null}
            {err ? (
              <p className="text-xs" style={{ color: "var(--warn)" }}>
                {err}
              </p>
            ) : null}
            {msg ? (
              <p className="text-xs" style={{ color: "var(--success)" }}>
                {msg}
              </p>
            ) : null}
            <button
              type="submit"
              disabled={busy}
              className="btn btn-primary w-full"
            >
              {busy ? "Please wait…" : mode === "signin" ? "Sign In" : "Register"}
            </button>
          </form>
        )}
        {user && status !== "loading" && (
          <button type="button" className="btn btn-outline w-full" onClick={() => void signOut()}>
            Sign Out
          </button>
        )}
      </div>
    </div>
  );
}
