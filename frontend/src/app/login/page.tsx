"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { Kicker } from "@/components/ui";

export default function LoginPage() {
  const router = useRouter();
  const { user, isSupabaseConfigured, signIn, signUp } = useAuth();
  const [mode, setMode] = React.useState<"signin" | "signup">("signin");
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [inviteCode, setInviteCode] = React.useState("");
  const [err, setErr] = React.useState<string | null>(null);
  const [msg, setMsg] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    setMsg(null);
    setBusy(true);
    try {
      if (mode === "signin") {
        await signIn(email, password);
        router.push("/");
      } else {
        await signUp(email, password, inviteCode);
        setMsg("Account created. You can now sign in.");
      }
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center px-4 py-12">
      <div className="card w-full max-w-md space-y-5 p-7">
        <div>
          <Kicker>ScholarForge AI · Private Beta</Kicker>
          <h1 className="display mt-3 text-[30px]">
            {mode === "signin" ? "Sign in" : "Create account"}
          </h1>
          <p className="mt-1.5 text-xs text-dim">
            {isSupabaseConfigured
              ? "Access your isolated academic manuscripts, citations, and exports."
              : "Local development mode is active; cloud sign-in is not required."}
          </p>
        </div>

        {!isSupabaseConfigured || user ? (
          <div className="space-y-3">
            <p className="text-xs text-dim">
              {user
                ? `Signed in as ${user.email}.`
                : "Cloud authentication is not configured on this local instance."}
            </p>
            <Link href="/" className="btn btn-primary w-full">
              Return to Studio
            </Link>
          </div>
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
      </div>
    </div>
  );
}
