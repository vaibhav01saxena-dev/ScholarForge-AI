"use client";

import * as React from "react";
import {
  AlertTriangle,
  BookOpen,
  Check,
  ExternalLink,
  Eye,
  FileText,
  Loader2,
  Plus,
  Save,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import { EmptyState } from "@/components/shared/empty-state";
import { useAuthenticatedBlobUrl } from "@/components/shared/authenticated-media";
import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  deleteReference,
  type DetectedSection,
  getReferenceFilePath,
  downloadAuthenticatedFile,
  listReferences,
  type ReferenceDocument,
  updateReferenceStructure,
  uploadReferencePdf,
  type WorkspaceScope,
} from "@/lib/api";
import { cn } from "@/lib/utils";

function ReferencePdfPreview({
  refId,
  filename,
}: {
  refId: string;
  filename: string;
}) {
  const { blobUrl, loading, error, retry } = useAuthenticatedBlobUrl(
    getReferenceFilePath(refId)
  );
  if (loading) {
    return (
      <div className="flex h-[520px] items-center justify-center text-xs text-muted-foreground">
        Loading PDF preview…
      </div>
    );
  }
  if (error || !blobUrl) {
    return (
      <div role="alert" className="flex h-[520px] flex-col items-center justify-center gap-2 text-xs text-muted-foreground">
        <span>Unable to load PDF preview.</span>
        <Button type="button" variant="outline" size="sm" onClick={retry}>
          Retry
        </Button>
      </div>
    );
  }
  return (
    <iframe
      src={blobUrl}
      title={`Preview of ${filename}`}
      className="h-[520px] w-full"
    />
  );
}

export default function ReferencesPage() {
  const [references, setReferences] = React.useState<ReferenceDocument[]>([]);
  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [editableSections, setEditableSections] = React.useState<DetectedSection[]>([]);
  const [editableDocClass, setEditableDocClass] = React.useState<string>("academic_document");
  const [search, setSearch] = React.useState("");
  const [uploadScope, setUploadScope] = React.useState<WorkspaceScope>("shared");
  const [loading, setLoading] = React.useState(true);
  const [loadFailed, setLoadFailed] = React.useState(false);
  const [reloadTick, setReloadTick] = React.useState(0);
  const [uploadProgress, setUploadProgress] = React.useState<number | null>(null);
  const [processing, setProcessing] = React.useState(false);
  const [savingStructure, setSavingStructure] = React.useState(false);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const [statusMsg, setStatusMsg] = React.useState<string | null>(null);
  const fileInputRef = React.useRef<HTMLInputElement>(null);

  const selectReference = React.useCallback((ref: ReferenceDocument | null) => {
    if (ref) {
      setSelectedId(ref.id);
      setEditableSections(ref.template_profile.detected_sections);
      setEditableDocClass(ref.template_profile.document_class);
    } else {
      setSelectedId(null);
      setEditableSections([]);
      setEditableDocClass("academic_document");
    }
  }, []);

  React.useEffect(() => {
    let active = true;
    listReferences()
      .then((data) => {
        if (!active) return;
        setReferences(data);
        setErrorMsg(null);
        if (data.length > 0) {
          selectReference(data[0]);
        }
      })
      .catch((err) => {
        if (!active) return;
        setLoadFailed(true);
        setErrorMsg(
          err instanceof Error
            ? err.message
            : "Unable to load references."
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectReference, reloadTick]);

  const selectedRef = React.useMemo(
    () => references.find((r) => r.id === selectedId) ?? null,
    [references, selectedId]
  );

  const filteredRefs = React.useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return references;
    return references.filter(
      (r) =>
        r.original_filename.toLowerCase().includes(q) ||
        r.template_profile.document_class.toLowerCase().includes(q) ||
        r.template_profile.citation_profile.detected_style.toLowerCase().includes(q)
    );
  }, [references, search]);

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorMsg(null);
    setStatusMsg(null);
    setUploadProgress(0);
    setProcessing(false);

    try {
      const uploaded = await uploadReferencePdf(file, uploadScope, (pct) => {
        setUploadProgress(pct);
        if (pct >= 100) setProcessing(true);
      });
      setReferences((prev) => [uploaded, ...prev]);
      selectReference(uploaded);
      setStatusMsg(
        `Analyzed "${uploaded.original_filename}" (${uploaded.page_count} pages).`
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "PDF upload failed.");
    } finally {
      setUploadProgress(null);
      setProcessing(false);
      e.target.value = "";
    }
  };

  const handleDelete = async (refId: string) => {
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await deleteReference(refId);
      const remaining = references.filter((r) => r.id !== refId);
      setReferences(remaining);
      if (selectedId === refId) {
        selectReference(remaining[0] ?? null);
      }
      setStatusMsg("Reference PDF deleted.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to delete reference.");
    }
  };

  const handleAddSection = () => {
    setEditableSections((prev) => [
      ...prev,
      {
        id: `sec-${Date.now()}`,
        level: 1,
        number: `${prev.length + 1}`,
        title: "New Section",
        page: 1,
      },
    ]);
  };

  const handleUpdateSection = (
    index: number,
    patch: Partial<DetectedSection>
  ) => {
    setEditableSections((prev) =>
      prev.map((item, idx) => (idx === index ? { ...item, ...patch } : item))
    );
  };

  const handleRemoveSection = (index: number) => {
    setEditableSections((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleSaveStructure = async () => {
    if (!selectedRef) return;
    setSavingStructure(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const updated = await updateReferenceStructure(selectedRef.id, {
        document_class: editableDocClass,
        detected_sections: editableSections,
      });
      setReferences((prev) =>
        prev.map((r) => (r.id === updated.id ? updated : r))
      );
      setStatusMsg("Template structure saved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save structure.");
    } finally {
      setSavingStructure(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Library · Reference PDF Analyzer"
        title="Reference Library"
        description="Upload reference PDFs to extract structural hierarchy, page geometry, typography, and citation patterns for formatting guidance."
        actions={
          <div className="flex items-center gap-2">
            <Select
              value={uploadScope}
              onValueChange={(v) => v && setUploadScope(v as WorkspaceScope)}
            >
              <SelectTrigger className="w-40" aria-label="Target module scope">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="shared">Shared Template</SelectItem>
                <SelectItem value="project_report">Project Report</SelectItem>
                <SelectItem value="research_paper">Research Paper</SelectItem>
              </SelectContent>
            </Select>

            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,application/pdf"
              onChange={handleUpload}
              className="hidden"
            />
            <Button
              size="sm"
              disabled={uploadProgress !== null}
              onClick={() => fileInputRef.current?.click()}
              className="gap-1.5"
            >
              {uploadProgress !== null ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Upload className="h-3.5 w-3.5" />
              )}
              {processing
                ? "Analyzing PDF..."
                : uploadProgress !== null
                  ? `Uploading ${uploadProgress}%`
                  : "Upload PDF"}
            </Button>
          </div>
        }
      />

      {uploadProgress !== null ? (
        <div className="space-y-1.5 rounded-md border border-border bg-card p-3">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-foreground">
              {processing
                ? "Extracting layout, typography, and section hierarchy..."
                : "Uploading PDF..."}
            </span>
            <span className="font-mono text-[11px] text-muted-foreground">
              {uploadProgress}%
            </span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
            <div
              className="h-full bg-primary transition-all duration-150"
              style={{ width: `${uploadProgress}%` }}
            />
          </div>
        </div>
      ) : null}

      {errorMsg ? (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3.5 py-2.5 text-xs text-destructive">
          {errorMsg}
        </div>
      ) : null}

      {statusMsg ? (
        <div className="flex items-center gap-2 rounded-md border border-border bg-muted/40 px-3.5 py-2 text-xs text-foreground">
          <Check className="h-3.5 w-3.5 text-primary" />
          <span>{statusMsg}</span>
        </div>
      ) : null}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative w-full sm:w-80">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by filename, class, or citation..."
            className="pl-8"
            aria-label="Search references"
          />
        </div>
        <span className="font-mono text-xs text-muted-foreground">
          {filteredRefs.length} reference{filteredRefs.length === 1 ? "" : "s"}
        </span>
      </div>

      {loading ? (
        <div className="flex items-center justify-center rounded-md border border-border bg-card py-12 text-xs text-muted-foreground">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          Loading reference library...
        </div>
      ) : loadFailed ? (
        <div role="alert" className="flex flex-col items-center justify-center gap-3 rounded-md border border-border bg-card py-12 text-xs text-muted-foreground">
          <span>{errorMsg || "Unable to load reference library."}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => { setLoading(true); setLoadFailed(false); setReloadTick((n) => n + 1); }}>
            Retry
          </Button>
        </div>
      ) : filteredRefs.length === 0 ? (
        <EmptyState
          icon={BookOpen}
          title="No reference PDFs uploaded"
          description="Upload an academic report or research paper PDF (up to 20 MB) to inspect its layout, margins, typography, and editable section outline."
          action={
            <Button
              size="sm"
              variant="outline"
              onClick={() => fileInputRef.current?.click()}
              className="gap-1.5"
            >
              <Upload className="h-3.5 w-3.5" />
              Upload Reference PDF
            </Button>
          }
          note="Reference PDFs are used for formatting & structural guidance only"
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Reference List */}
          <div className="space-y-2 lg:col-span-4">
            {filteredRefs.map((ref) => {
              const isSelected = ref.id === selectedRef?.id;
              return (
                <div
                  key={ref.id}
                  onClick={() => selectReference(ref)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") selectReference(ref);
                  }}
                  className={cn(
                    "cursor-pointer rounded-md border p-3.5 transition-colors",
                    isSelected
                      ? "border-primary bg-card"
                      : "border-border bg-card/60 hover:border-foreground/25"
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2">
                      <FileText className="h-4 w-4 shrink-0 text-primary" />
                      <span className="truncate text-xs font-medium text-foreground">
                        {ref.original_filename}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDelete(ref.id);
                      }}
                      className="shrink-0 text-muted-foreground hover:text-destructive"
                      aria-label={`Delete ${ref.original_filename}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-muted-foreground">
                    <span>{ref.page_count} pages</span>
                    <span>{(ref.file_size / 1024).toFixed(0)} KB</span>
                    <span>
                      {ref.template_profile.page_dimensions?.paper_size ?? "PDF"}
                    </span>
                    {ref.is_scanned ? (
                      <span className="text-amber-600 dark:text-amber-400">
                        Scanned
                      </span>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Reference Inspector */}
          {selectedRef ? (
            <div className="rounded-md border border-border bg-card lg:col-span-8">
              <div className="flex flex-col gap-2 border-b border-border px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  <h2 className="truncate text-sm font-semibold text-foreground">
                    {selectedRef.original_filename}
                  </h2>
                  <p className="font-mono text-[11px] text-muted-foreground">
                    {selectedRef.template_profile.guidance_note}
                  </p>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-1.5"
                  onClick={() =>
                    void downloadAuthenticatedFile(
                      getReferenceFilePath(selectedRef.id),
                      selectedRef.original_filename
                    )
                  }
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  Download PDF
                </Button>
              </div>

              {selectedRef.template_profile.extraction_limitations.length > 0 ? (
                <div className="mx-5 mt-4 flex items-start gap-2.5 rounded-md border border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs text-foreground">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                  <ul className="space-y-0.5">
                    {selectedRef.template_profile.extraction_limitations.map((lim, i) => (
                      <li key={i}>{lim}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <Tabs defaultValue="profile" className="p-5">
                <TabsList className="mb-4">
                  <TabsTrigger value="profile">Template Profile</TabsTrigger>
                  <TabsTrigger value="structure">
                    Structure ({editableSections.length})
                  </TabsTrigger>
                  <TabsTrigger value="preview">
                    <Eye className="mr-1.5 h-3.5 w-3.5" />
                    PDF Preview
                  </TabsTrigger>
                </TabsList>

                <TabsContent value="profile" className="space-y-5">
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-sm border border-border p-3">
                      <p className="font-mono text-[10px] uppercase text-muted-foreground">
                        Paper Size
                      </p>
                      <p className="mt-1 text-sm font-medium text-foreground">
                        {selectedRef.template_profile.page_dimensions?.paper_size ??
                          "Unknown"}
                      </p>
                      <p className="font-mono text-[11px] text-muted-foreground">
                        {selectedRef.template_profile.page_dimensions
                          ? `${selectedRef.template_profile.page_dimensions.width_mm} × ${selectedRef.template_profile.page_dimensions.height_mm} mm`
                          : "—"}
                      </p>
                    </div>

                    <div className="rounded-sm border border-border p-3">
                      <p className="font-mono text-[10px] uppercase text-muted-foreground">
                        Body Font
                      </p>
                      <p className="mt-1 text-sm font-medium text-foreground">
                        {selectedRef.template_profile.typography.body_font_size_pt
                          ? `${selectedRef.template_profile.typography.body_font_size_pt} pt`
                          : "—"}
                      </p>
                      <p className="truncate font-mono text-[11px] text-muted-foreground">
                        {selectedRef.template_profile.typography.font_families[0] ??
                          "N/A"}
                      </p>
                    </div>

                    <div className="rounded-sm border border-border p-3">
                      <p className="font-mono text-[10px] uppercase text-muted-foreground">
                        Citations
                      </p>
                      <p className="mt-1 text-sm font-medium uppercase text-foreground">
                        {selectedRef.template_profile.citation_profile.detected_style}
                      </p>
                      <p className="font-mono text-[11px] text-muted-foreground">
                        {selectedRef.template_profile.citation_profile.sample_count}{" "}
                        markers
                      </p>
                    </div>

                    <div className="rounded-sm border border-border p-3">
                      <p className="font-mono text-[10px] uppercase text-muted-foreground">
                        Tables Detected
                      </p>
                      <p className="mt-1 text-sm font-medium text-foreground">
                        {selectedRef.template_profile.table_count}
                      </p>
                      <p className="font-mono text-[11px] text-muted-foreground">
                        {selectedRef.is_scanned ? "Scanned PDF" : "Text layer OK"}
                      </p>
                    </div>
                  </div>

                  <div className="rounded-sm border border-border p-3.5 text-xs">
                    <p className="font-mono text-[11px] uppercase text-muted-foreground">
                      Estimated Margins (pt)
                    </p>
                    <div className="mt-2 grid grid-cols-4 gap-2 font-mono">
                      <span>
                        Top: {selectedRef.template_profile.margins_pt.top ?? "—"}
                      </span>
                      <span>
                        Bottom: {selectedRef.template_profile.margins_pt.bottom ?? "—"}
                      </span>
                      <span>
                        Left: {selectedRef.template_profile.margins_pt.left ?? "—"}
                      </span>
                      <span>
                        Right: {selectedRef.template_profile.margins_pt.right ?? "—"}
                      </span>
                    </div>
                  </div>

                  {selectedRef.page_previews.length > 0 ? (
                    <div className="space-y-2">
                      <p className="font-mono text-[11px] uppercase text-muted-foreground">
                        Extracted Text Excerpts (Read-Only)
                      </p>
                      <div className="space-y-2">
                        {selectedRef.page_previews.map((p) => (
                          <div
                            key={p.page}
                            className="rounded-sm border border-border bg-muted/30 p-3 text-xs"
                          >
                            <div className="mb-1 flex justify-between font-mono text-[11px] text-muted-foreground">
                              <span>Page {p.page}</span>
                              <span>{p.char_count} chars</span>
                            </div>
                            <p className="line-clamp-3 text-muted-foreground">
                              {p.excerpt || "(No embedded text on this page)"}
                            </p>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </TabsContent>

                <TabsContent value="structure" className="space-y-4">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                    <div className="flex items-center gap-2">
                      <Label htmlFor="doc-class-select" className="text-xs">
                        Document Class:
                      </Label>
                      <Select
                        value={editableDocClass}
                        onValueChange={(v) => v && setEditableDocClass(v)}
                      >
                        <SelectTrigger id="doc-class-select" className="w-44">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="project_report">Project Report</SelectItem>
                          <SelectItem value="research_paper">Research Paper</SelectItem>
                          <SelectItem value="academic_document">
                            Academic Document
                          </SelectItem>
                        </SelectContent>
                      </Select>
                    </div>

                    <div className="flex items-center gap-2">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={handleAddSection}
                        className="gap-1.5"
                      >
                        <Plus className="h-3.5 w-3.5" />
                        Add Section
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        disabled={savingStructure}
                        onClick={handleSaveStructure}
                        className="gap-1.5"
                      >
                        {savingStructure ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Save className="h-3.5 w-3.5" />
                        )}
                        Save Structure
                      </Button>
                    </div>
                  </div>

                  <Separator />

                  {editableSections.length === 0 ? (
                    <p className="py-6 text-center text-xs text-muted-foreground">
                      No sections detected. Click &quot;Add Section&quot; to define a
                      custom structural outline.
                    </p>
                  ) : (
                    <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
                      {editableSections.map((sec, idx) => (
                        <div
                          key={sec.id}
                          className="grid grid-cols-12 items-center gap-2 rounded-sm border border-border p-2"
                        >
                          <Input
                            value={sec.number}
                            onChange={(e) =>
                              handleUpdateSection(idx, { number: e.target.value })
                            }
                            placeholder="1.1"
                            className="col-span-2 h-7 font-mono text-xs"
                            aria-label="Section number"
                          />
                          <Input
                            value={sec.title}
                            onChange={(e) =>
                              handleUpdateSection(idx, { title: e.target.value })
                            }
                            placeholder="Section title"
                            className="col-span-6 h-7 text-xs"
                            aria-label="Section title"
                          />
                          <Input
                            type="number"
                            min={1}
                            max={4}
                            value={sec.level}
                            onChange={(e) =>
                              handleUpdateSection(idx, {
                                level: Math.min(4, Math.max(1, Number(e.target.value) || 1)),
                              })
                            }
                            className="col-span-1 h-7 font-mono text-xs"
                            aria-label="Heading level"
                            title="Heading level (1-4)"
                          />
                          <Input
                            type="number"
                            min={1}
                            value={sec.page}
                            onChange={(e) =>
                              handleUpdateSection(idx, {
                                page: Math.max(1, Number(e.target.value) || 1),
                              })
                            }
                            className="col-span-2 h-7 font-mono text-xs"
                            aria-label="Page number"
                            title="Page number"
                          />
                          <button
                            type="button"
                            onClick={() => handleRemoveSection(idx)}
                            className="col-span-1 flex justify-center text-muted-foreground hover:text-destructive"
                            aria-label="Remove section"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </TabsContent>

                <TabsContent value="preview">
                  <div className="overflow-hidden rounded-sm border border-border bg-muted/20">
                    <ReferencePdfPreview
                      refId={selectedRef.id}
                      filename={selectedRef.original_filename}
                    />
                  </div>
                </TabsContent>
              </Tabs>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
