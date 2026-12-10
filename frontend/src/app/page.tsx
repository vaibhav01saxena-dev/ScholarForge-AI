"use client";

import * as React from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { DocCover } from "@/components/doc-art";
import { Kicker, Progress } from "@/components/ui";
import {
  checkBackendHealth,
  listReferences,
  listSavedDocuments,
  listScreenshots,
  type SavedDocumentSummary,
} from "@/lib/api";
import {
  IconArrow,
  IconCamera,
  IconCheck,
  IconPaper,
  IconPlus,
  IconReferences,
  IconReport,
} from "@/lib/icons";

function humanStatusLabel(status: string): string {
  switch (status) {
    case "outline_ready":
      return "Outline Ready";
    case "generating":
      return "Generating";
    case "completed":
      return "Completed";
    case "partial_failure":
      return "Needs Attention";
    case "cancelled":
      return "Cancelled";
    case "failed":
      return "Generation Failed";
    default:
      return "Draft";
  }
}

export default function DashboardPage() {
  const { user } = useAuth();
  const [recentDocs, setRecentDocs] = React.useState<SavedDocumentSummary[]>([]);
  const [refCount, setRefCount] = React.useState<number>(0);
  const [shotCount, setShotCount] = React.useState<number>(0);
  const [loading, setLoading] = React.useState(true);
  const [fetchError, setFetchError] = React.useState<string | null>(null);

  React.useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      setFetchError(null);
      const healthy = await checkBackendHealth();
      if (!active) return;
      if (!healthy) {
        setFetchError(
          "Unable to reach the ScholarForge backend service. Verify the API server is running and CORS/API URL settings match."
        );
        setLoading(false);
        return;
      }
      try {
        const [docs, refs, shots] = await Promise.all([
          listSavedDocuments(),
          listReferences(),
          listScreenshots(),
        ]);
        if (!active) return;
        setRecentDocs(docs);
        setRefCount(refs.length);
        setShotCount(shots.length);
      } catch (err) {
        if (active) {
          setFetchError(
            err instanceof Error
              ? err.message
              : "Failed to load workspace summary from backend."
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [user]);

  const heroDoc = recentDocs[0] ?? null;
  const heroPct =
    heroDoc && heroDoc.section_count > 0
      ? Math.round((heroDoc.completed_count / heroDoc.section_count) * 100)
      : 0;

  const greetingName = user?.email ? user.email.split("@")[0] : "Researcher";

  return (
    <div className="space-y-8 pb-12">
      {/* Welcome band */}
      <section className="reveal pt-2">
        <Kicker>AI Academic Documentation Generator</Kicker>
        <h1 className="display mt-3 text-[clamp(32px,4.2vw,50px)]">
          ScholarForge
          <br />
          <em>{greetingName}</em>
        </h1>
        <p
          className="mt-3 max-w-[60ch] text-[13px]"
          style={{ color: "var(--text-dim)" }}
        >
          Automatically generate structured engineering project reports and
          evidence-grounded research paper drafts from your project brief,
          reference PDFs, code repositories, and approved citations.
        </p>
      </section>

      {fetchError ? (
        <div
          role="alert"
          className="card p-4 text-xs"
          style={{
            borderColor: "var(--warn)",
            background: "rgba(230, 100, 60, 0.08)",
            color: "var(--warn)",
          }}
        >
          {fetchError}
        </div>
      ) : null}

      {/* Resume + Workspace creation */}
      <section className="grid gap-4 lg:grid-cols-12">
        {/* Resume or Empty State Hero */}
        <div
          className="card card-lift reveal relative overflow-hidden lg:col-span-7"
          style={{ minHeight: 290 }}
        >
          <div
            className="pointer-events-none absolute inset-0"
            style={{
              background:
                "radial-gradient(420px 280px at 88% 0%, var(--accent-soft), transparent 70%)",
            }}
          />
          {loading ? (
            <div className="relative flex h-full flex-col justify-center p-7 text-xs text-dim">
              Loading your saved manuscripts…
            </div>
          ) : heroDoc ? (
            <>
              <div className="relative flex h-full flex-col p-6">
                <div className="flex items-center justify-between gap-2">
                  <span className="kicker">Continue Your Document</span>
                  <span className="chip">
                    <span className="dot" />
                    {heroDoc.workspace_type === "project_report"
                      ? "Project Report"
                      : "Research Paper"}
                  </span>
                </div>
                <h2 className="display mt-4 max-w-[18ch] text-[28px]">
                  {heroDoc.title}
                </h2>
                <div className="mt-3 flex flex-wrap gap-2">
                  <span className="chip">
                    {heroDoc.completed_count} of {heroDoc.section_count} sections
                  </span>
                  <span className="chip">
                    Updated {new Date(heroDoc.updated_at).toLocaleDateString()}
                  </span>
                </div>
                <div className="mt-4 max-w-[320px]">
                  <Progress value={heroPct} />
                  <div
                    className="mono mt-2 flex justify-between text-[8.5px] uppercase tracking-[0.12em]"
                    style={{ color: "var(--text-faint)" }}
                  >
                    <span>{heroPct}% generated</span>
                    <span>{humanStatusLabel(heroDoc.status)}</span>
                  </div>
                </div>
                <div className="mt-auto flex flex-wrap items-center gap-3 pt-5">
                  <Link
                    href={`/studio?workspace=${heroDoc.workspace_type}&draftId=${heroDoc.draft_id}`}
                    className="btn btn-primary"
                  >
                    Review Document <IconArrow size={14} />
                  </Link>
                  <Link
                    href={
                      heroDoc.workspace_type === "project_report"
                        ? "/project-report"
                        : "/research-paper"
                    }
                    className="btn btn-ghost"
                  >
                    Generation Setup
                  </Link>
                </div>
              </div>
              <div className="pointer-events-none absolute bottom-[-34px] right-[-24px] hidden w-[235px] rotate-[6deg] md:block">
                <DocCover
                  title={heroDoc.title}
                  kind={
                    heroDoc.workspace_type === "project_report"
                      ? "Project report"
                      : "Research paper"
                  }
                  completion={heroPct}
                />
              </div>
            </>
          ) : (
            <div className="relative flex h-full flex-col justify-between p-6">
              <div>
                <span className="kicker">Getting started</span>
                <h2 className="display mt-4 max-w-[18ch] text-[28px]">
                  No manuscripts drafted yet
                </h2>
                <p
                  className="mt-3 max-w-[44ch] text-[13px]"
                  style={{ color: "var(--text-dim)" }}
                >
                  Choose Project Report or Research Paper on the right to enter
                  your brief, attach reference PDFs or code evidence, and begin
                  drafting in the Writing Studio.
                </p>
              </div>
              <div className="flex flex-wrap gap-3 pt-5">
                <Link href="/project-report" className="btn btn-primary">
                  Start Project Report <IconArrow size={14} />
                </Link>
                <Link href="/research-paper" className="btn btn-outline">
                  Start Research Paper
                </Link>
              </div>
            </div>
          )}
        </div>

        {/* Two independent workspace entry cards */}
        <div className="reveal reveal-d1 grid gap-4 lg:col-span-5">
          <Link
            href="/project-report"
            className="card card-lift block p-5"
            style={{ borderColor: "var(--line-strong)" }}
          >
            <div className="flex items-start justify-between">
              <span
                className="grid place-items-center rounded-lg"
                style={{
                  width: 38,
                  height: 38,
                  background: "var(--accent-soft)",
                  color: "var(--accent)",
                }}
              >
                <IconReport size={19} />
              </span>
              <IconPlus size={16} className="text-faint" />
            </div>
            <h3 className="display mt-3 text-[19px]">New Project Report</h3>
            <p className="mt-1.5 text-[12px]" style={{ color: "var(--text-dim)" }}>
              Generate full engineering &amp; capstone reports from your brief,
              reference PDFs, GitHub/ZIP analysis, and web screenshots.
            </p>
          </Link>

          <Link
            href="/research-paper"
            className="card card-lift block p-5"
            style={{ borderColor: "var(--line-strong)" }}
          >
            <div className="flex items-start justify-between">
              <span
                className="grid place-items-center rounded-lg"
                style={{
                  width: 38,
                  height: 38,
                  background: "var(--accent-2-soft)",
                  color: "var(--accent-2)",
                }}
              >
                <IconPaper size={19} />
              </span>
              <IconPlus size={16} className="text-faint" />
            </div>
            <h3 className="display mt-3 text-[19px]">New Research Paper</h3>
            <p className="mt-1.5 text-[12px]" style={{ color: "var(--text-dim)" }}>
              Generate IEEE, ACM, APA &amp; Springer LNCS drafts grounded in
              verified Crossref/OpenAlex citations and validation checks.
            </p>
          </Link>
        </div>
      </section>

      {/* Recent Documents & Resource Libraries */}
      <section className="grid gap-4 lg:grid-cols-12">
        <div className="card p-5 lg:col-span-7">
          <div className="mb-4 flex items-center justify-between">
            <Kicker>Recent manuscripts</Kicker>
            <Link
              href="/documents"
              className="text-xs font-medium hover:underline"
              style={{ color: "var(--accent)" }}
            >
              View all ({recentDocs.length})
            </Link>
          </div>
          {recentDocs.length === 0 ? (
            <p className="py-6 text-xs" style={{ color: "var(--text-dim)" }}>
              Saved project report and research paper drafts will appear here.
            </p>
          ) : (
            <div className="divide-y" style={{ borderColor: "var(--line)" }}>
              {recentDocs.slice(0, 5).map((doc) => (
                <div
                  key={doc.draft_id}
                  className="flex items-center justify-between gap-3 py-3"
                >
                  <div className="min-w-0">
                    <Link
                      href={`/studio?workspace=${doc.workspace_type}&draftId=${doc.draft_id}`}
                      className="block truncate text-[13px] font-medium hover:underline"
                    >
                      {doc.title}
                    </Link>
                    <p
                      className="mono text-[10px]"
                      style={{ color: "var(--text-faint)" }}
                    >
                      {doc.workspace_type === "project_report"
                        ? "Project Report"
                        : "Research Paper"}{" "}
                      · {doc.completed_count}/{doc.section_count} sections ·{" "}
                      {humanStatusLabel(doc.status)}
                    </p>
                  </div>
                  <Link
                    href={`/studio?workspace=${doc.workspace_type}&draftId=${doc.draft_id}`}
                    className="btn btn-outline btn-sm shrink-0"
                  >
                    Review
                  </Link>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="grid gap-3 lg:col-span-5">
          <Link href="/references" className="card card-lift flex items-start gap-3 p-4">
            <span
              className="grid shrink-0 place-items-center rounded-lg"
              style={{
                width: 34,
                height: 34,
                background: "var(--accent-soft)",
                color: "var(--accent)",
              }}
            >
              <IconReferences size={16} />
            </span>
            <div>
              <div className="text-[13px] font-medium">
                Reference Library ({refCount})
              </div>
              <p className="mt-0.5 text-[11.5px]" style={{ color: "var(--text-dim)" }}>
                Upload template PDFs to extract headings, margins, and citation
                patterns.
              </p>
            </div>
          </Link>

          <Link href="/screenshots" className="card card-lift flex items-start gap-3 p-4">
            <span
              className="grid shrink-0 place-items-center rounded-lg"
              style={{
                width: 34,
                height: 34,
                background: "var(--accent-2-soft)",
                color: "var(--accent-2)",
              }}
            >
              <IconCamera size={16} />
            </span>
            <div>
              <div className="text-[13px] font-medium">
                Screenshot Library ({shotCount})
              </div>
              <p className="mt-0.5 text-[11.5px]" style={{ color: "var(--text-dim)" }}>
                Capture live web interfaces or upload annotated application
                figures.
              </p>
            </div>
          </Link>

          <div className="card p-4">
            <div className="flex items-center gap-2 text-xs font-medium">
              <IconCheck size={14} className="text-accent" />
              3-Step Evidence Workflow
            </div>
            <p
              className="mt-1.5 text-[11.5px] leading-relaxed"
              style={{ color: "var(--text-dim)" }}
            >
              1. Define brief &amp; template PDF · 2. Attach repo, screenshots
              &amp; citations · 3. Draft in Writing Studio, validate &amp; export.
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
