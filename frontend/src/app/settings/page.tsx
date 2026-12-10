"use client";

/**
 * Settings — the ONLY place where the appearance (Midnight Atelier dark /
 * Editorial Desk light / System) can be changed.
 */

import * as React from "react";
import { useAuth } from "@/components/auth-provider";
import { Kicker, Tabs } from "@/components/ui";
import {
  getAIStatus,
  getUsageSummary,
  type AIStatusResponse,
  type UsageSummary,
} from "@/lib/api";
import { useApp, type ThemePreference } from "@/lib/app-context";
import { IconCheck } from "@/lib/icons";

const THEMES: {
  id: ThemePreference;
  name: string;
  detail: string;
  swatches: string[];
}[] = [
  {
    id: "midnight",
    name: "Midnight Atelier",
    detail:
      "Ink-plum and obsidian surfaces, restrained brass accents, warm ivory manuscript sheets. Default.",
    swatches: ["#0f0b15", "#1a1424", "#e8b45a", "#f5edde"],
  },
  {
    id: "light",
    name: "Editorial Desk",
    detail:
      "Warm archival paper, subtle grid texture, cobalt ink, and restrained orange emphasis.",
    swatches: ["#f0e6d3", "#f8f1e3", "#2545e0", "#d9622b"],
  },
  {
    id: "system",
    name: "System Preference",
    detail:
      "Follows your operating system light or dark setting automatically.",
    swatches: ["#0f0b15", "#f0e6d3", "#e8b45a", "#2545e0"],
  },
];

export default function SettingsPage() {
  const { theme, setTheme, showToast } = useApp();
  const { user, isSupabaseConfigured, signIn, signUp, signOut } = useAuth();
  const [tab, setTab] = React.useState("Appearance");

  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [inviteCode, setInviteCode] = React.useState("");
  const [authMode, setAuthMode] = React.useState<"signin" | "signup">("signin");
  const [authMsg, setAuthMsg] = React.useState<string | null>(null);
  const [authErr, setAuthErr] = React.useState<string | null>(null);

  const [usage, setUsage] = React.useState<UsageSummary | null>(null);
  const [aiStatus, setAiStatus] = React.useState<AIStatusResponse | null>(null);

  React.useEffect(() => {
    getUsageSummary().then(setUsage).catch(() => {});
    getAIStatus().then(setAiStatus).catch(() => {});
  }, [user]);

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthErr(null);
    setAuthMsg(null);
    try {
      if (authMode === "signin") {
        await signIn(email, password);
        setAuthMsg("Signed in.");
      } else {
        await signUp(email, password, inviteCode);
        setAuthMsg("Registration submitted.");
      }
    } catch (err) {
      setAuthErr(err instanceof Error ? err.message : "Authentication failed.");
    }
  };

  return (
    <div className="mx-auto max-w-[920px] space-y-6 pb-16">
      <section className="pt-2">
        <Kicker>Studio preferences · appearance lives here exclusively</Kicker>
        <h1 className="display mt-3 text-[clamp(28px,3.4vw,42px)]">Settings</h1>
      </section>

      <Tabs
        tabs={["Appearance", "Account & Quotas", "System"]}
        active={tab}
        onChange={setTab}
      />

      {tab === "Appearance" ? (
        <section className="grid gap-4 md:grid-cols-3">
          {THEMES.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => {
                setTheme(t.id);
                showToast(`Appearance set to ${t.name}`);
              }}
              className="card card-lift p-5 text-left"
              style={
                theme === t.id
                  ? { borderColor: "var(--accent)", boxShadow: "var(--shadow-1)" }
                  : undefined
              }
              aria-pressed={theme === t.id}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="display text-[17px]">{t.name}</span>
                {theme === t.id ? (
                  <span className="chip chip-accent">
                    <IconCheck size={11} /> active
                  </span>
                ) : null}
              </div>
              <p
                className="mt-2 text-[12px] leading-relaxed"
                style={{ color: "var(--text-dim)" }}
              >
                {t.detail}
              </p>
              <div className="mt-4 flex gap-1.5">
                {t.swatches.map((c, idx) => (
                  <span
                    key={`${t.id}-${idx}`}
                    className="rounded-full"
                    style={{
                      width: 18,
                      height: 18,
                      background: c,
                      border: "1px solid var(--line-strong)",
                    }}
                  />
                ))}
              </div>
            </button>
          ))}
          <p
            className="text-[11.5px] md:col-span-3"
            style={{ color: "var(--text-faint)" }}
          >
            Both appearances share identical navigation, layout, and document
            workflows. Manuscript sheets remain warm ivory in all themes.
          </p>
        </section>
      ) : null}

      {tab === "Account & Quotas" ? (
        <div className="space-y-4">
          <section className="card space-y-4 p-5">
            <Kicker>Account &amp; Beta Access</Kicker>
            {!isSupabaseConfigured ? (
              <p className="text-xs" style={{ color: "var(--text-dim)" }}>
                Running in local development mode without cloud sign-in. Drafts
                and evidence are stored locally on the backend.
              </p>
            ) : user ? (
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="text-xs">
                  <p className="font-medium">{user.email}</p>
                  <p className="mono text-[11px]" style={{ color: "var(--text-dim)" }}>
                    User ID: {user.id}
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-outline btn-sm"
                  onClick={() => void signOut()}
                >
                  Sign Out
                </button>
              </div>
            ) : (
              <form onSubmit={handleAuthSubmit} className="max-w-md space-y-3">
                <div className="flex gap-2">
                  <button
                    type="button"
                    className={`btn btn-sm ${authMode === "signin" ? "btn-primary" : "btn-outline"}`}
                    onClick={() => setAuthMode("signin")}
                  >
                    Sign In
                  </button>
                  <button
                    type="button"
                    className={`btn btn-sm ${authMode === "signup" ? "btn-primary" : "btn-outline"}`}
                    onClick={() => setAuthMode("signup")}
                  >
                    Register (Invite Only)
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
                {authMode === "signup" ? (
                  <input
                    className="input"
                    type="text"
                    required
                    placeholder="Beta invite code"
                    value={inviteCode}
                    onChange={(e) => setInviteCode(e.target.value)}
                  />
                ) : null}
                {authErr ? (
                  <p className="text-xs" style={{ color: "var(--warn)" }}>
                    {authErr}
                  </p>
                ) : null}
                {authMsg ? (
                  <p className="text-xs" style={{ color: "var(--success)" }}>
                    {authMsg}
                  </p>
                ) : null}
                <button type="submit" className="btn btn-primary btn-sm">
                  {authMode === "signin" ? "Sign In" : "Create Account"}
                </button>
              </form>
            )}
          </section>

          <section className="card space-y-3 p-5">
            <Kicker>Daily Usage &amp; Quotas</Kicker>
            {usage ? (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <div className="surface-2 rounded-lg border p-3">
                  <div className="label">Generations today</div>
                  <div className="mt-1 text-base font-semibold">
                    {usage.generations_used} / {usage.generations_limit}
                  </div>
                </div>
                <div className="surface-2 rounded-lg border p-3">
                  <div className="label">Tokens today</div>
                  <div className="mt-1 text-base font-semibold">
                    {usage.tokens_used.toLocaleString()} /{" "}
                    {usage.token_budget.toLocaleString()}
                  </div>
                </div>
                <div className="surface-2 rounded-lg border p-3">
                  <div className="label">Uploads today</div>
                  <div className="mt-1 text-base font-semibold">
                    {usage.uploads_used} / {usage.upload_limit}
                  </div>
                </div>
                <div className="surface-2 rounded-lg border p-3">
                  <div className="label">Active jobs</div>
                  <div className="mt-1 text-base font-semibold">
                    {usage.active_jobs} / {usage.max_concurrent_jobs}
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-xs" style={{ color: "var(--text-dim)" }}>
                Usage telemetry unavailable while disconnected.
              </p>
            )}
          </section>
        </div>
      ) : null}

      {tab === "System" ? (
        <section className="card space-y-3 p-5 text-xs">
          <Kicker>AI Provider &amp; Server Readiness</Kicker>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="surface-2 rounded-lg border p-3">
              <div className="label">Gemini</div>
              <div className="mt-1 font-medium">
                {aiStatus?.gemini?.configured
                  ? `Configured (${aiStatus.gemini.model})`
                  : "Not configured"}
              </div>
            </div>
            <div className="surface-2 rounded-lg border p-3">
              <div className="label">OpenAI</div>
              <div className="mt-1 font-medium">
                {aiStatus?.openai?.configured
                  ? `Configured (${aiStatus.openai.model})`
                  : "Not configured"}
              </div>
            </div>
          </div>
          <p className="mono text-[11px]" style={{ color: "var(--text-faint)" }}>
            API keys are stored server-side only and never exposed to the
            browser.
          </p>
        </section>
      ) : null}
    </div>
  );
}
