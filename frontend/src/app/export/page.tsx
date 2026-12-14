"use client";

import * as React from "react";
import Link from "next/link";
import { ExportStepPanel } from "@/components/shared/export-step-panel";
import { Kicker } from "@/components/ui";
import { listSavedDocuments, type SavedDocumentSummary } from "@/lib/api";

export default function ExportPage() {
  const [docs, setDocs] = React.useState<SavedDocumentSummary[]>([]);
  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);

  React.useEffect(() => {
    let active = true;
    listSavedDocuments()
      .then((rows) => {
        if (!active) return;
        setErrorMsg(null);
        setDocs(rows);
        if (rows.length > 0) setSelectedId(rows[0].draft_id);
      })
      .catch((err) => {
        if (active) {
          setErrorMsg(err instanceof Error ? err.message : "Failed to load saved documents.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const selectedDoc = docs.find((d) => d.draft_id === selectedId) ?? null;

  return (
    <div className="mx-auto max-w-[960px] space-y-6 pb-16">
      <section className="pt-2">
        {errorMsg ? (
          <div role="alert" className="mb-3 rounded-md border border-destructive/40 bg-destructive/10 px-4 py-2 text-xs text-destructive">
            {errorMsg}
          </div>
        ) : null}
        <Kicker>Academic Output · PDF · DOCX · LaTeX</Kicker>
        <h1 className="display mt-3 text-[clamp(28px,3.4vw,42px)]">
          Export &amp; Validation
        </h1>
        <p className="mt-2 text-xs text-dim">
          Select any saved project report or research paper draft to run
          preflight checks and download formatted exports.
        </p>
      </section>

      {loading ? (
        <div className="card p-6 text-xs text-dim">Loading saved drafts…</div>
      ) : docs.length === 0 ? (
        <div className="card space-y-3 p-8 text-center">
          <p className="text-sm font-medium">No drafts available to export</p>
          <p className="text-xs text-dim">
            Create an outline in Project Reports or Research Papers first.
          </p>
          <div className="flex justify-center gap-3 pt-2">
            <Link href="/project-report" className="btn btn-primary btn-sm">
              Project Report
            </Link>
            <Link href="/research-paper" className="btn btn-outline btn-sm">
              Research Paper
            </Link>
          </div>
        </div>
      ) : (
        <>
          <div className="card flex flex-wrap items-center justify-between gap-3 p-4">
            <label htmlFor="export-draft-select" className="label">
              Active manuscript
            </label>
            <select
              id="export-draft-select"
              className="input !w-auto min-w-[260px]"
              value={selectedId ?? ""}
              onChange={(e) => setSelectedId(e.target.value)}
            >
              {docs.map((d) => (
                <option key={d.draft_id} value={d.draft_id}>
                  {d.title} (
                  {d.workspace_type === "project_report"
                    ? "Project Report"
                    : "Research Paper"}
                  )
                </option>
              ))}
            </select>
          </div>

          {selectedDoc ? (
            <ExportStepPanel
              workspaceType={selectedDoc.workspace_type}
              draftId={selectedDoc.draft_id}
              documentTitle={selectedDoc.title}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
