"use client";

import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { AuthenticatedImage } from "@/components/shared/authenticated-media";
import { DocumentEditorTools } from "@/components/shared/document-editor-tools";
import { FormattedMarkdown } from "@/components/shared/formatted-markdown";
import { Kicker } from "@/components/ui";
import {
  downloadAuthenticatedFile,
  getExportFilePath,
  getPaperDraft,
  getReportDraft,
  getScreenshotFilePath,
  listCitations,
  listSavedDocuments,
  listScreenshots,
  refineFullDocument,
  regeneratePaperSection,
  regenerateReportChapter,
  updatePaperSection,
  updateReportChapter,
  validatePaperDraft,
  type CitationRecord,
  type PaperDraftRecord,
  type PaperValidationResponse,
  type ReportDraftRecord,
  type SavedDocumentSummary,
  type ScreenshotRecord,
  type WorkspaceType,
} from "@/lib/api";
import { useApp } from "@/lib/app-context";
import { IconCheck, IconExport, IconRefresh } from "@/lib/icons";

function StudioInner() {
  const searchParams = useSearchParams();
  const { showToast } = useApp();

  const paramWs = searchParams.get("workspace") as WorkspaceType | null;
  const paramDraftId = searchParams.get("draftId");

  const [docs, setDocs] = React.useState<SavedDocumentSummary[]>([]);
  const [workspaceType, setWorkspaceType] = React.useState<WorkspaceType>(
    paramWs === "research_paper" ? "research_paper" : "project_report"
  );
  const [draftId, setDraftId] = React.useState<string | null>(paramDraftId);
  const [reportDraft, setReportDraft] = React.useState<ReportDraftRecord | null>(
    null
  );
  const [paperDraft, setPaperDraft] = React.useState<PaperDraftRecord | null>(
    null
  );
  const [activeSecId, setActiveSecId] = React.useState<string | null>(null);
  const [editorText, setEditorText] = React.useState("");
  const [mode, setMode] = React.useState<"preview" | "edit">("preview");
  const [previewScope, setPreviewScope] = React.useState<"section" | "full">(
    "section"
  );
  const [outlineOpen, setOutlineOpen] = React.useState(true);
  const [inspectorOpen, setInspectorOpen] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [regenBusy, setRegenBusy] = React.useState(false);
  const [refineAllBusy, setRefineAllBusy] = React.useState(false);
  const [exportBusy, setExportBusy] = React.useState<string | null>(null);
  const [shots, setShots] = React.useState<ScreenshotRecord[]>([]);
  const [citations, setCitations] = React.useState<CitationRecord[]>([]);
  const [validation, setValidation] =
    React.useState<PaperValidationResponse | null>(null);
  const [loading, setLoading] = React.useState(true);
  const textareaRef = React.useRef<HTMLTextAreaElement | null>(null);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);

  React.useEffect(() => {
    let active = true;
    listSavedDocuments()
      .then((rows) => {
        if (!active) return;
        setDocs(rows);
        if (!paramDraftId && rows.length > 0) {
          setWorkspaceType(rows[0].workspace_type);
          setDraftId(rows[0].draft_id);
        } else if (rows.length === 0) {
          setLoading(false);
        }
      })
      .catch((err) => {
        if (active) {
          setErrorMsg(
            err instanceof Error ? err.message : "Failed to load drafts."
          );
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [paramDraftId]);

  React.useEffect(() => {
    if (!draftId) return;
    let active = true;
    async function fetchDraft(ws: WorkspaceType, id: string) {
      try {
        if (ws === "project_report") {
          const d = await getReportDraft(id);
          if (!active) return;
          setReportDraft(d);
          setPaperDraft(null);
          setValidation(null);
          setCitations([]);
          const first = d.chapters[0] ?? null;
          setActiveSecId(first?.id ?? null);
          setEditorText(first?.content_markdown ?? "");
          const s = await listScreenshots({ projectId: d.project_id }).catch(
            () => []
          );
          if (active) setShots(s);
        } else {
          const d = await getPaperDraft(id);
          if (!active) return;
          setPaperDraft(d);
          setReportDraft(null);
          const first = d.sections[0] ?? null;
          setActiveSecId(first?.id ?? null);
          setEditorText(first?.content_markdown ?? "");
          const [s, c] = await Promise.all([
            listScreenshots({ projectId: d.project_id }).catch(() => []),
            listCitations(d.project_id).catch(() => []),
          ]);
          if (!active) return;
          setShots(s);
          setCitations(c.filter((item) => item.approved));
        }
        if (active) setErrorMsg(null);
      } catch (err) {
        if (active) {
          setErrorMsg(
            err instanceof Error ? err.message : "Failed to load manuscript."
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void fetchDraft(workspaceType, draftId);
    return () => {
      active = false;
    };
  }, [workspaceType, draftId]);

  const sections = React.useMemo(() => {
    if (workspaceType === "project_report" && reportDraft) {
      return reportDraft.chapters
        .filter((c) => c.include_in_report)
        .map((c) => ({
          id: c.id,
          key: c.section_key,
          title: c.title,
          status: c.status,
          content: c.content_markdown,
          dataTable: "",
          mermaid: c.mermaid_diagram || "",
          screenshots: c.placed_screenshots || [],
        }));
    }
    if (workspaceType === "research_paper" && paperDraft) {
      return paperDraft.sections
        .filter((s) => s.include_in_paper)
        .map((s) => ({
          id: s.id,
          key: s.section_key,
          title: s.title,
          status: s.status,
          content: s.content_markdown,
          dataTable: s.data_table_markdown || "",
          mermaid: s.mermaid_chart || "",
          screenshots: [] as Array<{ id: string; figure_label: string; title: string; caption: string }>,
        }));
    }
    return [];
  }, [workspaceType, reportDraft, paperDraft]);

  const activeSec =
    sections.find((s) => s.id === activeSecId) ?? sections[0] ?? null;
  const dirty = Boolean(activeSec && editorText !== activeSec.content);

  React.useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  const handleSelectSection = (sec: (typeof sections)[number]) => {
    if (dirty && sec.id !== activeSec?.id) {
      if (!window.confirm("You have unsaved edits in this section. Discard them and switch?")) {
        return;
      }
    }
    setActiveSecId(sec.id);
    setEditorText(sec.content);
    setPreviewScope("section");
  };

  const handleSave = async () => {
    if (!draftId || !activeSec || saving) return;
    setSaving(true);
    try {
      if (workspaceType === "project_report") {
        const ch = reportDraft?.chapters.find((c) => c.id === activeSec.id);
        const updated = await updateReportChapter(
          draftId,
          activeSec.id,
          editorText,
          ch?.revision
        );
        setReportDraft(updated);
      } else {
        const sec = paperDraft?.sections.find((s) => s.id === activeSec.id);
        const updated = await updatePaperSection(
          draftId,
          activeSec.id,
          editorText,
          sec?.revision
        );
        setPaperDraft(updated);
      }
      showToast("Section changes saved");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const handleRegenerate = async () => {
    if (!draftId || !activeSec) return;
    setRegenBusy(true);
    try {
      let refreshedStatus: string | undefined;
      let refreshedError: string | undefined;
      if (workspaceType === "project_report") {
        const updated = await regenerateReportChapter(draftId, activeSec.id);
        setReportDraft(updated);
        const refreshed = updated.chapters.find((c) => c.id === activeSec.id);
        if (refreshed) {
          setEditorText(refreshed.content_markdown);
          refreshedStatus = refreshed.status;
          refreshedError = refreshed.error_message;
        }
      } else {
        const updated = await regeneratePaperSection(draftId, activeSec.id);
        setPaperDraft(updated);
        const refreshed = updated.sections.find((s) => s.id === activeSec.id);
        if (refreshed) {
          setEditorText(refreshed.content_markdown);
          refreshedStatus = refreshed.status;
          refreshedError = refreshed.error_message;
        }
      }
      if (refreshedStatus === "failed") {
        showToast(refreshedError || "Section regeneration failed");
      } else {
        showToast("Section regenerated");
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Regeneration failed");
    } finally {
      setRegenBusy(false);
    }
  };

  const handleValidate = async () => {
    if (!draftId || workspaceType !== "research_paper") return;
    try {
      const res = await validatePaperDraft(draftId);
      setValidation(res);
      showToast(
        res.submission_ready
          ? "Manuscript validation passed"
          : `${res.warning_count} warnings, ${res.error_count} errors found`
      );
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Validation failed");
    }
  };

  const handleRefineAll = async () => {
    if (!draftId) return;
    setRefineAllBusy(true);
    try {
      const res = await refineFullDocument(workspaceType, draftId);
      if (workspaceType === "project_report") {
        const d = await getReportDraft(draftId);
        setReportDraft(d);
        const cur = d.chapters.find((c) => c.id === activeSecId);
        if (cur) setEditorText(cur.content_markdown);
      } else {
        const d = await getPaperDraft(draftId);
        setPaperDraft(d);
        const cur = d.sections.find((s) => s.id === activeSecId);
        if (cur) setEditorText(cur.content_markdown);
      }
      if ((res.failed_count ?? 0) > 0) {
        showToast(
          `Refined ${res.refined_count} section(s), ${res.failed_count} failed (${res.skipped_count} skipped)`
        );
      } else {
        showToast(
          res.refined_count > 0
            ? `Refined ${res.refined_count} section(s) (${res.skipped_count} already clean)`
            : "All sections passed quality checks; no extra LLM calls needed"
        );
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Document refinement failed");
    } finally {
      setRefineAllBusy(false);
    }
  };

  const handleQuickExport = async (fmt: "pdf" | "docx" | "latex") => {
    if (!draftId) return;
    setExportBusy(fmt);
    const ext = fmt === "latex" ? "latex.zip" : fmt;
    try {
      await downloadAuthenticatedFile(
        getExportFilePath(workspaceType, draftId, fmt),
        `scholarforge-${draftId}.${ext}`
      );
      showToast(`Downloaded ${fmt.toUpperCase()}`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Export failed");
    } finally {
      setExportBusy(null);
    }
  };

  if (loading && docs.length === 0) {
    return (
      <div className="card p-8 text-center text-xs text-dim">
        Loading Document Review Studio…
      </div>
    );
  }

  if (!draftId || docs.length === 0) {
    return (
      <div className="card mx-auto max-w-xl space-y-4 p-8 text-center">
        <Kicker>Document Review Studio</Kicker>
        {errorMsg ? (
          <div role="alert" className="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-xs text-red-400">
            {errorMsg}
          </div>
        ) : null}
        <h1 className="display text-[26px]">No generated document selected</h1>
        <p className="text-xs text-dim">
          Generate a Project Report or Research Paper first, then review the
          formatted output, inspect evidence, and export PDF, DOCX, or LaTeX
          here.
        </p>
        <div className="flex flex-wrap justify-center gap-3 pt-2">
          <Link href="/project-report" className="btn btn-primary btn-sm">
            Generate Project Report
          </Link>
          <Link href="/research-paper" className="btn btn-outline btn-sm">
            Generate Research Paper
          </Link>
        </div>
      </div>
    );
  }

  const currentDocSummary = docs.find((d) => d.draft_id === draftId);

  return (
    <div className="space-y-4 pb-12">
      {/* Studio Review & Export Toolbar */}
      <div className="card flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Select generated document"
            className="input !h-8 !w-auto min-w-[220px] !text-xs"
            value={draftId}
            onChange={(e) => {
              if (dirty && !window.confirm("Discard unsaved edits in this section and switch documents?")) {
                return;
              }
              const found = docs.find((d) => d.draft_id === e.target.value);
              if (found) {
                setWorkspaceType(found.workspace_type);
                setDraftId(found.draft_id);
              }
            }}
          >
            {docs.map((d) => (
              <option key={d.draft_id} value={d.draft_id}>
                {d.title} (
                {d.workspace_type === "project_report" ? "Report" : "Paper"})
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setOutlineOpen((v) => !v)}
            className={`btn btn-sm ${outlineOpen ? "btn-outline" : "btn-ghost"}`}
          >
            {outlineOpen ? "Hide Outline" : "Outline"}
          </button>
          <button
            type="button"
            onClick={() => setInspectorOpen((v) => !v)}
            className={`btn btn-sm ${inspectorOpen ? "btn-outline" : "btn-ghost"}`}
          >
            {inspectorOpen ? "Hide Evidence" : "Evidence"}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {mode === "preview" ? (
            <button
              type="button"
              onClick={() =>
                setPreviewScope((s) => (s === "section" ? "full" : "section"))
              }
              className="btn btn-outline btn-sm"
            >
              {previewScope === "section"
                ? "Full Document Preview"
                : "Section Preview"}
            </button>
          ) : null}

          <button
            type="button"
            onClick={() => setMode(mode === "preview" ? "edit" : "preview")}
            className={`btn btn-sm ${mode === "edit" ? "btn-primary" : "btn-outline"}`}
          >
            {mode === "preview" ? "Edit Section" : "Back to Preview"}
          </button>

          {mode === "edit" ? (
            <button
              type="button"
              onClick={() => void handleSave()}
              disabled={saving}
              className="btn btn-primary btn-sm"
            >
              <IconCheck size={13} />
              {saving ? "Saving…" : "Save"}
            </button>
          ) : null}

          {workspaceType === "research_paper" ? (
            <button
              type="button"
              onClick={() => void handleValidate()}
              className="btn btn-outline btn-sm"
            >
              Validate
            </button>
          ) : null}

          <button
            type="button"
            disabled={refineAllBusy}
            onClick={() => void handleRefineAll()}
            className="btn btn-outline btn-sm"
            title="Run deterministic quality checks and selectively polish sections"
          >
            {refineAllBusy ? "Refining…" : "Refine Document"}
          </button>

          <button
            type="button"
            disabled={exportBusy !== null}
            onClick={() => void handleQuickExport("pdf")}
            className="btn btn-primary btn-sm"
          >
            <IconExport size={13} />
            {exportBusy === "pdf" ? "Exporting…" : "PDF"}
          </button>
          <button
            type="button"
            disabled={exportBusy !== null}
            onClick={() => void handleQuickExport("docx")}
            className="btn btn-outline btn-sm"
          >
            {exportBusy === "docx" ? "…" : "DOCX"}
          </button>
          <button
            type="button"
            disabled={exportBusy !== null}
            onClick={() => void handleQuickExport("latex")}
            className="btn btn-outline btn-sm"
          >
            {exportBusy === "latex" ? "…" : "LaTeX"}
          </button>
        </div>
      </div>

      {errorMsg ? (
        <div
          className="card p-3 text-xs"
          style={{ borderColor: "var(--warn)", color: "var(--warn)" }}
        >
          {errorMsg}
        </div>
      ) : null}

      {/* Review Studio 3-Column Workspace */}
      <div className="grid items-start gap-4 lg:grid-cols-12">
        {outlineOpen ? (
          <aside className="card space-y-2 p-4 lg:col-span-3">
            <Kicker>Chapter Outline</Kicker>
            <div className="space-y-1 pt-1">
              {sections.map((sec, idx) => {
                const isActive =
                  previewScope === "section" && activeSec?.id === sec.id;
                return (
                  <button
                    key={sec.id}
                    type="button"
                    onClick={() => handleSelectSection(sec)}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition-colors"
                    style={{
                      background: isActive ? "var(--accent-soft)" : "transparent",
                      color: isActive ? "var(--accent)" : "var(--text-dim)",
                      fontWeight: isActive ? 600 : 400,
                    }}
                  >
                    <span className="truncate">
                      {idx + 1}. {sec.title}
                    </span>
                    <span className="mono text-[9px] uppercase opacity-70">
                      {sec.status}
                    </span>
                  </button>
                );
              })}
            </div>
          </aside>
        ) : null}

        {/* Center: Warm Ivory Manuscript Preview / Optional Editor */}
        <section
          className={`space-y-4 ${
            outlineOpen && inspectorOpen
              ? "lg:col-span-6"
              : outlineOpen || inspectorOpen
                ? "lg:col-span-9"
                : "lg:col-span-12"
          }`}
        >
          <div className="paper p-6 sm:p-10">
            <div className="relative z-[1] space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-black/10 pb-3">
                <div>
                  <div
                    className="mono text-[9px] uppercase tracking-[0.16em]"
                    style={{ color: "var(--paper-ink-dim)" }}
                  >
                    {currentDocSummary?.title || "Document"}
                  </div>
                  <h2
                    className="serif mt-1 text-2xl font-medium"
                    style={{ color: "var(--paper-ink)" }}
                  >
                    {mode === "preview" && previewScope === "full"
                      ? "Complete Document Preview"
                      : activeSec?.title || "Select a section"}
                  </h2>
                </div>
                {activeSec && previewScope === "section" ? (
                  <button
                    type="button"
                    onClick={() => void handleRegenerate()}
                    disabled={regenBusy}
                    className="inline-flex items-center gap-1.5 rounded-full border border-black/20 px-3 py-1 text-[11px] font-medium hover:bg-black/5"
                    style={{ color: "var(--paper-ink)" }}
                  >
                    <IconRefresh size={12} />
                    {regenBusy ? "Regenerating…" : "Regenerate Section"}
                  </button>
                ) : null}
              </div>

              {mode === "edit" ? (
                <textarea
                  ref={textareaRef}
                  value={editorText}
                  onChange={(e) => setEditorText(e.target.value)}
                  rows={18}
                  aria-label="Manuscript section editor"
                  className="paper-body w-full resize-y bg-transparent outline-none"
                  placeholder="Edit generated section content…"
                />
              ) : previewScope === "full" ? (
                <div className="space-y-8">
                  <p className="text-[11px] italic text-black/60">
                    Draft preview — only included sections are shown; TOC pagination, two-column layout, and rasterized diagrams are finalized on export.
                  </p>
                  {sections
                    .filter((sec) => !(workspaceType === "project_report" && (sec.key === "title_page" || sec.key === "table_of_contents")))
                    .map((sec, idx) => (
                    <article key={sec.id} className="space-y-3">
                      <h2
                        className="serif border-b border-black/10 pb-1 text-xl font-medium"
                        style={{ color: "var(--paper-ink)" }}
                      >
                        {idx + 1}. {sec.title}
                      </h2>
                      <FormattedMarkdown content={sec.content} />
                      {sec.dataTable ? <FormattedMarkdown content={sec.dataTable} /> : null}
                      {sec.mermaid ? (
                        <p className="rounded border border-black/10 bg-black/[0.03] px-3 py-2 text-[11px] text-black/70">
                          [Diagram included on export for {sec.title}]
                        </p>
                      ) : null}
                      {sec.screenshots.length > 0 ? (
                        <div className="space-y-1 text-[11px] text-black/70">
                          {sec.screenshots.map((shot) => (
                            <p key={shot.id}>
                              <strong>{shot.figure_label}:</strong> {shot.caption}
                            </p>
                          ))}
                        </div>
                      ) : null}
                    </article>
                  ))}
                </div>
              ) : (
                <FormattedMarkdown content={editorText} />
              )}
            </div>
          </div>

          {mode === "edit" && activeSec ? (
            <DocumentEditorTools
              workspaceType={workspaceType}
              draftId={draftId}
              sectionId={activeSec.id}
              sectionTitle={activeSec.title}
              markdown={editorText}
              textareaRef={textareaRef}
              allSections={sections.map((s) => ({
                id: s.id,
                title: s.title,
                content_markdown: s.content,
              }))}
              onApplyMarkdown={(nextText) => setEditorText(nextText)}
            />
          ) : null}
        </section>

        {/* Right: Contextual Evidence Inspector */}
        {inspectorOpen ? (
          <aside className="card space-y-4 p-4 lg:col-span-3">
            <Kicker>Evidence Inspector</Kicker>

            {validation ? (
              <div className="surface-2 space-y-2 rounded-lg border p-3 text-xs">
                <div className="font-medium">
                  Human Review:{" "}
                  {validation.human_review_ready ? "Ready" : "Incomplete"}
                </div>
                <div className="font-medium">
                  Submission:{" "}
                  {validation.submission_ready ? "Ready" : "Not Ready"}
                </div>
                <div className="text-[11px] text-dim">
                  {validation.error_count} errors · {validation.warning_count}{" "}
                  warnings · {validation.unresolved_review_flags} review markers
                </div>
              </div>
            ) : null}

            <div className="space-y-2">
              <div className="label">Project Screenshots ({shots.length})</div>
              {shots.length === 0 ? (
                <p className="text-[11px] text-dim">
                  No screenshots attached to this project.
                </p>
              ) : (
                <div className="space-y-2">
                  {shots.slice(0, 4).map((s) => (
                    <div
                      key={s.id}
                      className="surface-2 rounded-lg border p-2 text-[11px]"
                    >
                      <AuthenticatedImage
                        path={getScreenshotFilePath(s.id)}
                        alt={s.title}
                        className="mb-1.5 h-20 w-full rounded object-cover"
                      />
                      <div className="truncate font-medium">{s.title}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {workspaceType === "research_paper" ? (
              <div className="space-y-2">
                <div className="label">
                  Approved Citations ({citations.length})
                </div>
                {citations.length === 0 ? (
                  <p className="text-[11px] text-dim">
                    No approved citations yet.
                  </p>
                ) : (
                  <ul className="space-y-1.5 text-[11px] text-dim">
                    {citations.slice(0, 6).map((c, idx) => (
                      <li key={c.id} className="surface-2 rounded border p-2">
                        <span className="mono font-semibold text-accent">
                          [{idx + 1}]
                        </span>{" "}
                        {c.title} ({c.year || "n.d."})
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}
          </aside>
        ) : null}
      </div>
    </div>
  );
}

export default function StudioPage() {
  return (
    <React.Suspense
      fallback={
        <div className="card p-8 text-center text-xs text-dim">
          Loading Document Review Studio…
        </div>
      }
    >
      <StudioInner />
    </React.Suspense>
  );
}
