"use client";

import * as React from "react";
import { AlertTriangle, FileDown, Loader2, ShieldAlert } from "lucide-react";
import {
  downloadAuthenticatedFile,
  type ExportPreflightResponse,
  getExportFilePath,
  getExportPreflight,
  type WorkspaceType,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";

interface ExportStepPanelProps {
  workspaceType: WorkspaceType;
  draftId: string | null;
  documentTitle: string;
}

export function ExportStepPanel({
  workspaceType,
  draftId,
  documentTitle,
}: ExportStepPanelProps) {
  const [preflight, setPreflight] = React.useState<ExportPreflightResponse | null>(
    null
  );
  const [loading, setLoading] = React.useState(false);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!draftId) return;
    let active = true;
    getExportPreflight(workspaceType, draftId)
      .then((res) => {
        if (active) setPreflight(res);
      })
      .catch((err) => {
        if (active) {
          setErrorMsg(
            err instanceof Error ? err.message : "Could not check export readiness."
          );
        }
      });
    return () => {
      active = false;
    };
  }, [workspaceType, draftId]);

  const handleRefreshPreflight = async () => {
    if (!draftId) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await getExportPreflight(workspaceType, draftId);
      setPreflight(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Preflight check failed.");
    } finally {
      setLoading(false);
    }
  };

  const [downloadingFmt, setDownloadingFmt] = React.useState<string | null>(null);

  const handleDownload = async (format: "pdf" | "docx" | "latex") => {
    if (!draftId) return;
    setDownloadingFmt(format);
    setErrorMsg(null);
    const ext = format === "latex" ? "latex.zip" : format;
    const safeTitle = (documentTitle || "scholarforge-document")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "");
    try {
      await downloadAuthenticatedFile(
        getExportFilePath(workspaceType, draftId, format),
        `${safeTitle || "document"}.${ext}`
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Export download failed.");
    } finally {
      setDownloadingFmt(null);
    }
  };

  if (!draftId) {
    return (
      <div className="rounded-md border border-dashed border-border bg-card/70 p-8 text-center text-sm text-muted-foreground">
        Create an outline and generate or write your sections in the{" "}
        <span className="font-medium text-foreground">Outline &amp; Writing</span>{" "}
        step before exporting.
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="rounded-md border border-border bg-card p-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="font-serif text-lg font-medium text-foreground">
              Export “{documentTitle || "Untitled Document"}”
            </h2>
            <p className="text-xs text-muted-foreground">
              Download formatted documents with page numbering, table of contents,
              figures, and bibliography.
            </p>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleRefreshPreflight}
            disabled={loading}
          >
            {loading ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : null}
            Refresh Review Check
          </Button>
        </div>

        <Separator className="my-5" />

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Button
            type="button"
            variant="default"
            className="w-full justify-start gap-2"
            disabled={downloadingFmt !== null}
            onClick={() => void handleDownload("pdf")}
          >
            {downloadingFmt === "pdf" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FileDown className="h-4 w-4" />
            )}
            {preflight && !preflight.structurally_complete ? "Download Draft PDF" : "Download PDF"}
          </Button>
          <Button
            type="button"
            variant="outline"
            className="w-full justify-start gap-2"
            disabled={downloadingFmt !== null}
            onClick={() => void handleDownload("docx")}
          >
            {downloadingFmt === "docx" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FileDown className="h-4 w-4" />
            )}
            {preflight && !preflight.structurally_complete ? "Download Draft DOCX" : "Download Editable DOCX"}
          </Button>
          <Button
            type="button"
            variant="outline"
            className="w-full justify-start gap-2"
            disabled={downloadingFmt !== null}
            onClick={() => void handleDownload("latex")}
          >
            {downloadingFmt === "latex" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FileDown className="h-4 w-4" />
            )}
            {preflight && !preflight.structurally_complete ? "Download Draft LaTeX (.zip)" : "Download LaTeX Source (.zip)"}
          </Button>
        </div>
      </div>

      {errorMsg ? (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-4 py-3 text-xs text-destructive">
          {errorMsg}
        </div>
      ) : null}

      {preflight ? (
        <div className="space-y-3 rounded-md border border-border bg-card p-5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 font-medium text-foreground">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400" />
              <span>
                Pre-Export Review ({preflight.unresolved_review_flags} unresolved{" "}
                <code className="font-mono">[REVIEW REQUIRED]</code> markers)
              </span>
            </div>
            <span className="text-[11px] font-normal text-muted-foreground">
              {preflight.completed_sections ?? 0}/{preflight.total_included_sections ?? 0} sections complete ·{" "}
              {preflight.structurally_complete ? "Structurally Complete" : "Draft Only"}
              {preflight.validation_stale ? " · Validation Stale" : ""}
            </span>
          </div>

          {preflight.warnings.length === 0 ? (
            <p className="text-muted-foreground">
              No unresolved content warnings detected.
            </p>
          ) : (
            <ul className="list-disc space-y-1 pl-5 text-muted-foreground">
              {preflight.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          )}

          {preflight.unsupported_formatting_notes.length > 0 ? (
            <div className="mt-3 rounded-sm border border-border bg-muted/40 p-3">
              <div className="mb-1 flex items-center gap-1.5 font-medium text-foreground">
                <ShieldAlert className="h-3.5 w-3.5 text-muted-foreground" />
                <span>Formatting Disclosures</span>
              </div>
              <ul className="space-y-0.5 text-muted-foreground">
                {preflight.unsupported_formatting_notes.map((n, i) => (
                  <li key={i}>• {n}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
