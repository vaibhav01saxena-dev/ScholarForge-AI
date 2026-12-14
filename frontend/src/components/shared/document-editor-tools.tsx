"use client";

import * as React from "react";
import {
  AlertTriangle,
  Check,
  Eye,
  FileDown,
  History,
  Loader2,
  RotateCcw,
  Sparkles,
} from "lucide-react";
import {
  type ExportPreflightResponse,
  downloadAuthenticatedFile,
  getExportFilePath,
  getExportPreflight,
  listSectionVersions,
  type QualityCheckResponse,
  refineSelectedText,
  type RefineTextResponse,
  restoreSectionVersion,
  runQualityCheck,
  type SectionVersionRecord,
  type WorkspaceType,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";

interface DocumentEditorToolsProps {
  workspaceType: WorkspaceType;
  draftId: string;
  sectionId: string;
  sectionTitle: string;
  markdown: string;
  writingSample?: string;
  provider?: "auto" | "gemini" | "openai";
  textareaRef: React.RefObject<HTMLTextAreaElement | null>;
  allSections: Array<{ id: string; title: string; content_markdown: string }>;
  onApplyMarkdown: (nextMarkdown: string) => void;
}

export function DocumentEditorTools({
  workspaceType,
  draftId,
  sectionId,
  sectionTitle,
  markdown,
  writingSample = "",
  provider = "auto",
  textareaRef,
  allSections,
  onApplyMarkdown,
}: DocumentEditorToolsProps) {
  const [viewMode, setViewMode] = React.useState<"edit" | "preview" | "full">(
    "edit"
  );
  const [versions, setVersions] = React.useState<SectionVersionRecord[]>([]);
  const [selectedVerId, setSelectedVerId] = React.useState("");
  const [refineResult, setRefineResult] = React.useState<RefineTextResponse | null>(
    null
  );
  const [selRange, setSelRange] = React.useState<{ start: number; end: number } | null>(
    null
  );
  const [quality, setQuality] = React.useState<QualityCheckResponse | null>(null);
  const [preflight, setPreflight] = React.useState<ExportPreflightResponse | null>(
    null
  );
  const [busy, setBusy] = React.useState<string | null>(null);
  const [msg, setMsg] = React.useState<string | null>(null);
  const [errMsg, setErrMsg] = React.useState<string | null>(null);

  React.useEffect(() => {
    let active = true;
    listSectionVersions(workspaceType, draftId, sectionId)
      .then((rows) => {
        if (!active) return;
        setRefineResult(null);
        setQuality(null);
        setVersions(rows);
        setSelectedVerId(rows[0]?.id ?? "");
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [workspaceType, draftId, sectionId]);

  const handleRefine = async (
    action: "grammar" | "academic" | "concise" | "clarity" | "precision"
  ) => {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart ?? 0;
    const end = el.selectionEnd ?? 0;
    const selected = markdown.slice(start, end).trim();
    if (selected.length < 3) {
      setErrMsg("Highlight a sentence or paragraph in the editor first.");
      return;
    }
    setBusy(`refine-${action}`);
    setErrMsg(null);
    setMsg(null);
    try {
      const res = await refineSelectedText({
        selected_text: selected,
        action,
        writing_sample: writingSample,
        provider,
      });
      setSelRange({ start, end });
      setRefineResult(res);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Refinement failed.");
    } finally {
      setBusy(null);
    }
  };

  const applyRefinement = () => {
    if (!refineResult || !selRange) return;
    const updated =
      markdown.slice(0, selRange.start) +
      refineResult.revised_text +
      markdown.slice(selRange.end);
    onApplyMarkdown(updated);
    setRefineResult(null);
    setSelRange(null);
    setMsg("Applied revised passage.");
  };

  const handleQualityCheck = async () => {
    setBusy("quality");
    setErrMsg(null);
    try {
      const res = await runQualityCheck(markdown);
      setQuality(res);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Quality check failed.");
    } finally {
      setBusy(null);
    }
  };

  const handleRestoreVersion = async () => {
    if (!selectedVerId) return;
    setBusy("restore");
    setErrMsg(null);
    try {
      const res = await restoreSectionVersion(
        workspaceType,
        draftId,
        sectionId,
        selectedVerId
      );
      onApplyMarkdown(res.content_markdown);
      setMsg("Restored previous section version.");
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Restore failed.");
    } finally {
      setBusy(null);
    }
  };

  const handlePreflight = async () => {
    setBusy("preflight");
    setErrMsg(null);
    try {
      const pf = await getExportPreflight(workspaceType, draftId);
      setPreflight(pf);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Preflight failed.");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-3">
      {/* Toolbar: View Mode, Refinement, Quality, Version History, Export */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-border bg-muted/30 p-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            type="button"
            variant={viewMode === "edit" ? "secondary" : "ghost"}
            size="sm"
            onClick={() => setViewMode("edit")}
            className="h-7 px-2 text-xs"
          >
            Edit
          </Button>
          <Button
            type="button"
            variant={viewMode === "preview" ? "secondary" : "ghost"}
            size="sm"
            onClick={() => setViewMode("preview")}
            className="h-7 gap-1 px-2 text-xs"
          >
            <Eye className="h-3 w-3" />
            Section Preview
          </Button>
          <Button
            type="button"
            variant={viewMode === "full" ? "secondary" : "ghost"}
            size="sm"
            onClick={() => setViewMode("full")}
            className="h-7 px-2 text-xs"
          >
            Full Document
          </Button>

          <Separator orientation="vertical" className="mx-1 h-4" />

          {(
            [
              ["grammar", "Grammar"],
              ["academic", "Academic"],
              ["concise", "Concise"],
              ["clarity", "Clarity"],
              ["precision", "Precision"],
            ] as const
          ).map(([act, label]) => (
            <Button
              key={act}
              type="button"
              variant="outline"
              size="sm"
              disabled={busy !== null}
              onClick={() => handleRefine(act)}
              className="h-7 gap-1 px-2 text-xs"
              title={`Refine highlighted text: ${label}`}
            >
              {busy === `refine-${act}` ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Sparkles className="h-3 w-3" />
              )}
              {label}
            </Button>
          ))}

          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={busy !== null}
            onClick={handleQualityCheck}
            className="h-7 px-2 text-xs"
          >
            Quality Check
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {versions.length > 0 ? (
            <div className="flex items-center gap-1">
              <History className="h-3.5 w-3.5 text-muted-foreground" />
              <select
                value={selectedVerId}
                onChange={(e) => setSelectedVerId(e.target.value)}
                className="h-7 rounded-sm border border-border bg-background px-1.5 text-xs"
                aria-label="Section version history"
              >
                {versions.map((v) => (
                  <option key={v.id} value={v.id}>
                    {new Date(v.created_at).toLocaleTimeString()} ({v.note || "edit"})
                  </option>
                ))}
              </select>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleRestoreVersion}
                disabled={busy !== null}
                className="h-7 gap-1 px-2 text-xs"
              >
                <RotateCcw className="h-3 w-3" />
                Restore
              </Button>
            </div>
          ) : null}

          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handlePreflight}
            disabled={busy !== null}
            className="h-7 px-2 text-xs"
          >
            Export Check
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-7 gap-1 px-2 text-xs"
            onClick={() =>
              void downloadAuthenticatedFile(
                getExportFilePath(workspaceType, draftId, "pdf"),
                `document-${draftId}.pdf`
              )
            }
          >
            <FileDown className="h-3 w-3" />
            PDF
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-7 gap-1 px-2 text-xs"
            onClick={() =>
              void downloadAuthenticatedFile(
                getExportFilePath(workspaceType, draftId, "docx"),
                `document-${draftId}.docx`
              )
            }
          >
            <FileDown className="h-3 w-3" />
            DOCX
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-7 gap-1 px-2 text-xs"
            onClick={() =>
              void downloadAuthenticatedFile(
                getExportFilePath(workspaceType, draftId, "latex"),
                `document-${draftId}-latex.zip`
              )
            }
          >
            <FileDown className="h-3 w-3" />
            LaTeX ZIP
          </Button>
        </div>
      </div>

      {errMsg ? (
        <div className="rounded-sm border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {errMsg}
        </div>
      ) : null}
      {msg ? (
        <div className="flex items-center gap-1.5 rounded-sm border border-border bg-muted/40 px-3 py-1.5 text-xs">
          <Check className="h-3.5 w-3.5 text-primary" />
          <span>{msg}</span>
        </div>
      ) : null}

      {/* Original vs Revised Diff Preview */}
      {refineResult ? (
        <div className="space-y-2 rounded-sm border border-primary/40 bg-card p-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[11px] uppercase text-primary">
              Suggested Revision ({refineResult.action})
            </span>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setRefineResult(null)}
                className="h-6 px-2 text-xs"
              >
                Discard
              </Button>
              <Button
                type="button"
                size="sm"
                onClick={applyRefinement}
                className="h-6 px-2 text-xs"
              >
                Apply Revision
              </Button>
            </div>
          </div>
          {refineResult.safe_to_apply === false && refineResult.invariant_warnings?.length ? (
            <div className="rounded-sm border border-amber-500/40 bg-amber-500/10 p-2 text-[11px] text-amber-800 dark:text-amber-300">
              <strong>Protected-fact warning:</strong>{" "}
              {refineResult.invariant_warnings.join(" ")}
            </div>
          ) : null}
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div className="rounded-sm border border-border bg-muted/30 p-2">
              <p className="mb-1 font-mono text-[10px] uppercase text-muted-foreground">
                Original
              </p>
              <p className="whitespace-pre-wrap text-muted-foreground">
                {refineResult.original_text}
              </p>
            </div>
            <div className="rounded-sm border border-border bg-background p-2">
              <p className="mb-1 font-mono text-[10px] uppercase text-primary">
                Revised
              </p>
              <p className="whitespace-pre-wrap text-foreground">
                {refineResult.revised_text}
              </p>
            </div>
          </div>
        </div>
      ) : null}

      {/* Quality Check Output */}
      {quality &&
      (quality.repetitive_phrases.length > 0 ||
        quality.unsupported_claims.length > 0 ||
        quality.missing_evidence.length > 0) ? (
        <div className="space-y-1.5 rounded-sm border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
          <p className="font-medium text-foreground">Writing Quality Diagnostics:</p>
          {quality.missing_evidence.length > 0 ? (
            <p className="text-muted-foreground">
              Missing Evidence: {quality.missing_evidence.join(" | ")}
            </p>
          ) : null}
          {quality.unsupported_claims.length > 0 ? (
            <p className="text-muted-foreground">
              Potential Unsupported Claims: {quality.unsupported_claims.join(" | ")}
            </p>
          ) : null}
          {quality.repetitive_phrases.length > 0 ? (
            <p className="text-muted-foreground">
              Repetitive Phrases: {quality.repetitive_phrases.join(", ")}
            </p>
          ) : null}
        </div>
      ) : null}

      {/* Export Preflight Warnings */}
      {preflight ? (
        <div className="space-y-1.5 rounded-sm border border-border bg-muted/30 p-3 text-xs">
          <div className="flex items-center gap-1.5 font-medium text-foreground">
            <AlertTriangle className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
            <span>
              Export Preflight ({preflight.unresolved_review_flags} unresolved review flags)
            </span>
          </div>
          {preflight.warnings.map((w, i) => (
            <p key={i} className="text-muted-foreground">
              • {w}
            </p>
          ))}
          {preflight.unsupported_formatting_notes.map((n, i) => (
            <p key={i} className="font-mono text-[11px] text-muted-foreground">
              Note: {n}
            </p>
          ))}
        </div>
      ) : null}

      {/* Formatted Section Preview or Full Document Preview */}
      {viewMode === "preview" ? (
        <div className="max-h-[540px] overflow-y-auto rounded-md border border-border bg-background px-8 py-7 font-serif text-[15px] leading-[1.7]">
          <div className="mx-auto max-w-2xl">
            <h4 className="mb-4 border-b border-border pb-2.5 text-xl font-medium tracking-tight text-foreground">
              {sectionTitle}
            </h4>
            <div className="whitespace-pre-wrap text-foreground/90">
              {markdown || "(Empty section)"}
            </div>
          </div>
        </div>
      ) : viewMode === "full" ? (
        <div className="max-h-[600px] overflow-y-auto rounded-md border border-border bg-background px-8 py-8 font-serif text-[15px] leading-[1.7]">
          <div className="mx-auto max-w-2xl space-y-8">
            {allSections.map((sec, idx) => (
              <article
                key={sec.id}
                className="space-y-2.5 border-b border-border pb-6 last:border-0"
              >
                <h4 className="text-lg font-medium tracking-tight text-foreground">
                  {idx + 1}. {sec.title}
                </h4>
                <div className="whitespace-pre-wrap text-foreground/90">
                  {sec.content_markdown || "(No content yet)"}
                </div>
              </article>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}
