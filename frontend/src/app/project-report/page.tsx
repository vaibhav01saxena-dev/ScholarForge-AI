"use client";

import * as React from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Check,
  FileCode2,
  FileDown,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Sparkles,
  Square,
  Trash2,
} from "lucide-react";
import { PageHeader } from "@/components/shared/page-header";
import { DocumentEditorTools } from "@/components/shared/document-editor-tools";
import { ExportStepPanel } from "@/components/shared/export-step-panel";
import { ProjectAnalyzersPanel } from "@/components/shared/project-analyzers-panel";
import { ProjectBriefPanel } from "@/components/shared/project-brief-panel";
import { WorkflowStepper } from "@/components/shared/workflow-stepper";
import { AuthenticatedImage } from "@/components/shared/authenticated-media";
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
import { Tabs, TabsContent } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import {
  type AIStatusResponse,
  cancelReportGeneration,
  createReportOutline,
  getAIStatus,
  getLatestReportDraft,
  getReportDraft,
  getScreenshotFilePath,
  regenerateReportChapter,
  type ReportChapterRecord,
  type ReportDraftRecord,
  retryFailedChapters,
  startReportGeneration,
  updateReportChapter,
  updateReportOutline,
} from "@/lib/api";
import { cn } from "@/lib/utils";

export default function ProjectReportPage() {
  const [activeProjectId, setActiveProjectId] = React.useState<string | null>(() => {
    if (typeof window === "undefined") return null;
    return new URLSearchParams(window.location.search).get("projectId");
  });
  const [requestedDraftId, setRequestedDraftId] = React.useState<string | null>(() => {
    if (typeof window === "undefined") return null;
    return new URLSearchParams(window.location.search).get("draftId");
  });
  const [activeStep, setActiveStep] = React.useState<string>("details");
  const [hasTitle, setHasTitle] = React.useState(false);
  const [hasRefs, setHasRefs] = React.useState(false);
  const [title, setTitle] = React.useState("");
  const [author, setAuthor] = React.useState("");
  const [institution, setInstitution] = React.useState("");
  const [template, setTemplate] = React.useState("engineering-capstone");

  // AI & Draft state
  const [aiStatus, setAiStatus] = React.useState<AIStatusResponse | null>(null);
  const [provider, setProvider] = React.useState<"auto" | "gemini" | "openai">("auto");
  const [tone, setTone] = React.useState("formal_academic");
  const [targetPages, setTargetPages] = React.useState(25);
  const [contentLength, setContentLength] = React.useState("standard");
  const [writingSample, setWritingSample] = React.useState("");

  const [draft, setDraft] = React.useState<ReportDraftRecord | null>(null);
  const [outlineDirty, setOutlineDirty] = React.useState(false);
  const [activeChapterId, setActiveChapterId] = React.useState<string | null>(null);
  const [chapterMarkdown, setChapterMarkdown] = React.useState("");
  const [busyAction, setBusyAction] = React.useState<string | null>(null);
  const [statusMsg, setStatusMsg] = React.useState<string | null>(null);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const editorRef = React.useRef<HTMLTextAreaElement>(null);
  const loadSeqRef = React.useRef(0);

  React.useEffect(() => {
    getAIStatus()
      .then(setAiStatus)
      .catch(() => {});
  }, []);

  const syncDraftState = React.useCallback((nextDraft: ReportDraftRecord | null) => {
    setDraft(nextDraft);
    setOutlineDirty(false);
    if (!nextDraft) {
      setActiveChapterId(null);
      setChapterMarkdown("");
      return;
    }
    setTone(nextDraft.tone);
    setTargetPages(nextDraft.target_pages);
    setContentLength(nextDraft.content_length);
    setWritingSample(nextDraft.writing_sample);
    setActiveChapterId((prev) => {
      const stillExists = nextDraft.chapters.find((c) => c.id === prev);
      const chosen = stillExists ?? nextDraft.chapters[0] ?? null;
      setChapterMarkdown(chosen ? chosen.content_markdown : "");
      return chosen ? chosen.id : null;
    });
  }, []);

  const handleActiveProjectChange = React.useCallback(
    (projectId: string | null) => {
      loadSeqRef.current += 1;
      setActiveProjectId(projectId);
      setRequestedDraftId(null);
      syncDraftState(null);
      setErrorMsg(null);
      setStatusMsg(null);
      if (typeof window !== "undefined") {
        const url = new URL(window.location.href);
        if (projectId) url.searchParams.set("projectId", projectId);
        else url.searchParams.delete("projectId");
        url.searchParams.delete("draftId");
        window.history.replaceState({}, "", url.pathname + url.search);
      }
    },
    [syncDraftState]
  );

  React.useEffect(() => {
    if (!activeProjectId) return;
    const seq = ++loadSeqRef.current;
    let active = true;
    const loader = requestedDraftId
      ? getReportDraft(requestedDraftId)
      : getLatestReportDraft(activeProjectId);
    loader
      .then((d) => {
        if (!active || seq !== loadSeqRef.current) return;
        if (d && d.project_id !== activeProjectId) {
          syncDraftState(null);
          if (requestedDraftId) {
            setErrorMsg("The requested draft does not belong to the selected project.");
          }
          return;
        }
        syncDraftState(d);
      })
      .catch((err) => {
        if (!active || seq !== loadSeqRef.current) return;
        if (requestedDraftId) {
          syncDraftState(null);
          setErrorMsg(
            err instanceof Error
              ? `Requested draft unavailable: ${err.message}`
              : "The requested draft is unavailable or was deleted."
          );
          return;
        }
        setErrorMsg(err instanceof Error ? err.message : "Unable to load project draft.");
      });
    return () => {
      active = false;
    };
  }, [activeProjectId, requestedDraftId, syncDraftState]);

  const activeChapterIdRef = React.useRef<string | null>(activeChapterId);
  React.useEffect(() => {
    activeChapterIdRef.current = activeChapterId;
  }, [activeChapterId]);

  // Poll sequentially while draft is actively generating (never overlapping)
  React.useEffect(() => {
    const draftId = draft?.id;
    const draftStatus = draft?.status;
    if (!draftId || draftStatus !== "generating") return;
    let cancelled = false;
    let timerId: number | undefined;

    const poll = async () => {
      try {
        const updated = await getReportDraft(draftId);
        if (cancelled) return;
        const curChapterId = activeChapterIdRef.current;
        setDraft((prevDraft) => {
          if (curChapterId) {
            const ch = updated.chapters.find((c) => c.id === curChapterId);
            if (ch) {
              const prevSaved = prevDraft?.chapters.find((c) => c.id === curChapterId)?.content_markdown ?? "";
              setChapterMarkdown((prevMd) => (prevMd === prevSaved ? ch.content_markdown : prevMd));
            }
          }
          return updated;
        });
        if (updated.status === "generating" && !cancelled) {
          timerId = window.setTimeout(poll, 1500);
        }
      } catch (err) {
        if (!cancelled) {
          const isPermanent =
            typeof err === "object" &&
            err !== null &&
            "transient" in err &&
            (err as { transient?: boolean }).transient === false;
          setErrorMsg(
            err instanceof Error
              ? err.message
              : "Lost connection while checking generation progress."
          );
          if (!isPermanent) {
            timerId = window.setTimeout(poll, 4000);
          }
        }
      }
    };

    timerId = window.setTimeout(poll, 1500);
    return () => {
      cancelled = true;
      if (timerId !== undefined) window.clearTimeout(timerId);
    };
  }, [draft?.id, draft?.status]);

  const activeChapter: ReportChapterRecord | null = React.useMemo(
    () => draft?.chapters.find((c) => c.id === activeChapterId) ?? null,
    [draft, activeChapterId]
  );

  const handleSelectChapter = (ch: ReportChapterRecord) => {
    setActiveChapterId(ch.id);
    setChapterMarkdown(ch.content_markdown);
  };

  const handleSyncTopMeta = React.useCallback(
    (meta: {
      title: string;
      author: string;
      institution: string;
      reportTemplate?: string;
    }) => {
      if (meta.title !== undefined) setTitle(meta.title);
      if (meta.author) setAuthor(meta.author);
      if (meta.institution) setInstitution(meta.institution);
      if (meta.reportTemplate) setTemplate(meta.reportTemplate);
    },
    []
  );

  const handleBriefStatusChange = React.useCallback(
    ({ hasTitle: ht, hasRefs: hr }: { hasTitle: boolean; hasRefs: boolean }) => {
      setHasTitle(ht);
      setHasRefs(hr);
    },
    []
  );

  const handleCreateOutline = async () => {
    if (!activeProjectId) {
      setErrorMsg("Save or select a project brief first.");
      return;
    }
    setBusyAction("outline");
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const created = await createReportOutline({
        project_id: activeProjectId,
        tone,
        target_pages: targetPages,
        content_length: contentLength,
        writing_sample: writingSample,
      });
      syncDraftState(created);
      setStatusMsg(`Generated editable outline (${created.chapters.length} sections).`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create outline.");
    } finally {
      setBusyAction(null);
    }
  };

  const saveOutlineInternal = async (): Promise<ReportDraftRecord | null> => {
    if (!draft) return null;
    const updated = await updateReportOutline(draft.id, {
      tone,
      target_pages: targetPages,
      content_length: contentLength,
      writing_sample: writingSample,
      expected_revision: draft.revision,
      chapters: draft.chapters.map((c) => ({
        id: c.id,
        section_key: c.section_key,
        title: c.title,
        include_in_report: c.include_in_report,
      })),
    });
    syncDraftState(updated);
    return updated;
  };

  const handleSaveOutline = async () => {
    if (!draft || busyAction !== null) return;
    setBusyAction("save-outline");
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await saveOutlineInternal();
      setStatusMsg("Outline & settings saved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save outline.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleAddSection = () => {
    if (!draft) return;
    const newCh: ReportChapterRecord = {
      id: `tmp-${Date.now()}`,
      draft_id: draft.id,
      order_index: draft.chapters.length,
      section_key: `custom_${Date.now()}`,
      title: "Custom Section",
      include_in_report: true,
      status: "pending",
      content_markdown: "",
      mermaid_diagram: "",
      placed_screenshots: [],
      missing_flags: [],
      error_message: "",
      prompt_tokens: 0,
      completion_tokens: 0,
      updated_at: new Date().toISOString(),
    };
    setOutlineDirty(true);
    setDraft({ ...draft, chapters: [...draft.chapters, newCh] });
  };

  const handleToggleChapterInclude = (chId: string) => {
    if (!draft) return;
    setOutlineDirty(true);
    setDraft({
      ...draft,
      chapters: draft.chapters.map((c) =>
        c.id === chId ? { ...c, include_in_report: !c.include_in_report } : c
      ),
    });
  };

  const handleRemoveChapter = (chId: string) => {
    if (!draft) return;
    setOutlineDirty(true);
    setDraft({
      ...draft,
      chapters: draft.chapters.filter((c) => c.id !== chId),
    });
  };

  const handleStartGeneration = async () => {
    if (!draft || !activeProjectId || draft.project_id !== activeProjectId || busyAction !== null) return;
    setBusyAction("generate");
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const targetDraft = outlineDirty ? await saveOutlineInternal() : draft;
      if (!targetDraft) return;
      const hasCompleted = targetDraft.chapters.some(
        (c) => c.include_in_report && c.status === "completed" && c.content_markdown.trim()
      );
      let overwriteExisting = false;
      if (hasCompleted) {
        overwriteExisting = window.confirm(
          "Some chapters already have completed content. Click OK to regenerate and overwrite them (prior versions are saved), or Cancel to generate only pending/incomplete chapters."
        );
      }
      const started = await startReportGeneration(targetDraft.id, provider, {
        overwrite_existing: overwriteExisting,
        expected_revision: targetDraft.revision,
      });
      syncDraftState(started);
      setStatusMsg("Chapter-wise report generation started.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to start generation.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCancelGeneration = async () => {
    if (!draft) return;
    try {
      const updated = await cancelReportGeneration(draft.id);
      setDraft(updated);
      setStatusMsg("Cancellation requested; stopping after current chapter.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Cancel failed.");
    }
  };

  const handleRetryFailed = async () => {
    if (!draft) return;
    setBusyAction("retry");
    setErrorMsg(null);
    try {
      const updated = await retryFailedChapters(draft.id, provider);
      syncDraftState(updated);
      setStatusMsg("Retrying failed chapters.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Retry failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRegenerateChapter = async () => {
    if (!draft || !activeChapter) return;
    setBusyAction("regen-chapter");
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const updated = await regenerateReportChapter(
        draft.id,
        activeChapter.id,
        provider
      );
      syncDraftState(updated);
      setStatusMsg(`Regenerated "${activeChapter.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Regeneration failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveChapterEdits = async () => {
    if (!draft || !activeChapter) return;
    setBusyAction("save-chapter");
    setErrorMsg(null);
    try {
      const updated = await updateReportChapter(
        draft.id,
        activeChapter.id,
        chapterMarkdown,
        activeChapter.revision
      );
      syncDraftState(updated);
      setStatusMsg(`Saved edits to "${activeChapter.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save chapter.");
    } finally {
      setBusyAction(null);
    }
  };

  const isGenerating = draft?.status === "generating";
  const hasFailed = Boolean(draft?.chapters.some((c) => c.status === "failed"));
  const anyAiConfigured = Boolean(
    aiStatus?.gemini.configured || aiStatus?.openai.configured
  );
  const showMissingAiBanner = aiStatus !== null && !anyAiConfigured;
  const hasAnyOutput = Boolean(
    draft?.chapters.some((c) => c.status === "completed")
  );
  const hasGenerated = draft?.status === "completed";
  const workflowSteps = [
    { id: "details", label: "Project Details", completed: Boolean(activeProjectId && hasTitle) },
    { id: "references", label: "Reference Material", completed: hasRefs, optional: true },
    { id: "evidence", label: "Supporting Evidence", completed: Boolean(activeProjectId), optional: true },
    { id: "outline", label: "Outline & Generate", completed: hasGenerated },
    { id: "export", label: hasAnyOutput && !hasGenerated ? "Review & Export (Draft)" : "Review & Export", completed: hasGenerated },
  ];
  const nextHint = !activeProjectId
    ? "Save your project details"
    : !draft
      ? "Generate an automatic chapter outline"
      : !hasAnyOutput
        ? "Click Generate Report to draft all chapters with AI"
        : !hasGenerated
          ? "Generation incomplete — retry failed chapters or export as draft"
          : "Review in Document Review Studio or export PDF, DOCX, or LaTeX";

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Project Report Workspace"
        title={title.trim() || "Untitled Project Report"}
        description="Prepare your project details, attach supporting evidence, draft chapters, and export your final report."
        actions={
          <>
            {hasGenerated && draft ? (
              <Link href={`/studio?workspace=project_report&draftId=${draft.id}`}>
                <Button variant="outline" size="sm" className="gap-1.5">
                  Review Document
                </Button>
              </Link>
            ) : null}
            <Button
              variant="outline"
              size="sm"
              onClick={() => setActiveStep("export")}
              disabled={!draft}
              title={!draft ? "Generate an outline first to enable export" : undefined}
              className="gap-1.5"
            >
              <FileDown className="h-3.5 w-3.5" />
              Export
            </Button>

            {isGenerating ? (
              <Button
                variant="destructive"
                size="sm"
                onClick={handleCancelGeneration}
                className="gap-1.5"
              >
                <Square className="h-3.5 w-3.5" />
                Cancel
              </Button>
            ) : (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!activeProjectId || busyAction !== null}
                  title={
                    !activeProjectId
                      ? "Save or select a project in Step 1 first"
                      : undefined
                  }
                  onClick={handleCreateOutline}
                  className="gap-1.5"
                >
                  {busyAction === "outline" ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3.5 w-3.5" />
                  )}
                  Generate Outline
                </Button>
                <Button
                  size="sm"
                  disabled={!draft || draft.project_id !== activeProjectId || busyAction !== null}
                  title={
                    !draft || draft.project_id !== activeProjectId
                      ? "Create an outline for the selected project first"
                      : undefined
                  }
                  onClick={handleStartGeneration}
                  className="gap-1.5"
                >
                  {busyAction === "generate" ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  Generate Report
                </Button>
              </>
            )}
          </>
        }
      />

      {showMissingAiBanner ? (
        <div className="rounded-md border border-border bg-card px-4 py-2.5 text-xs text-muted-foreground">
          AI drafting keys are not configured on the server yet. You can still organize
          details, edit outlines, write manually, and export documents.
        </div>
      ) : null}

      <WorkflowStepper
        steps={workflowSteps}
        activeStep={activeStep}
        onSelectStep={setActiveStep}
        nextHint={nextHint}
      />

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

      <Tabs value={activeStep} onValueChange={setActiveStep} className="space-y-5">
        <TabsContent value="details">
          <ProjectBriefPanel
            workspaceType="project_report"
            selectedProjectId={activeProjectId}
            reportTemplate={template}
            onActiveProjectChange={handleActiveProjectChange}
            onBriefStatusChange={handleBriefStatusChange}
            onSyncTopMeta={handleSyncTopMeta}
          />
        </TabsContent>

        <TabsContent value="references">
          <div className="space-y-4">
            <div className="rounded-md border border-border bg-card p-5 text-sm">
              <h2 className="font-serif text-base font-medium text-foreground">
                Reference Formatting Templates
              </h2>
              <p className="mt-1 text-xs text-muted-foreground">
                Link uploaded PDFs in Project Details (Associated Reference Templates) or
                upload new sample reports in the{" "}
                <a href="/references" className="font-medium text-primary underline">
                  Reference Library
                </a>
                .
              </p>
            </div>
            <ProjectBriefPanel
              workspaceType="project_report"
              selectedProjectId={activeProjectId}
              reportTemplate={template}
              onActiveProjectChange={handleActiveProjectChange}
              onBriefStatusChange={handleBriefStatusChange}
              onSyncTopMeta={handleSyncTopMeta}
            />
          </div>
        </TabsContent>

        <TabsContent value="evidence">
          <ProjectAnalyzersPanel
            workspaceType="project_report"
            projectId={activeProjectId}
          />
        </TabsContent>

        <TabsContent value="export">
          <ExportStepPanel
            workspaceType="project_report"
            draftId={draft?.id ?? null}
            documentTitle={title}
          />
        </TabsContent>

        <TabsContent value="outline">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Left Column: Generation Settings & Editable Chapter Outline */}
            <div className="space-y-5 lg:col-span-4">
              <section className="space-y-3 rounded-md border border-border bg-card p-4">
                <h2 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
                  Generation Settings
                </h2>

                <div className="grid grid-cols-2 gap-2.5">
                  <div className="space-y-1">
                    <Label htmlFor="ai-provider" className="text-xs">
                      AI Provider
                    </Label>
                    <Select
                      value={provider}
                      onValueChange={(v) =>
                        v && setProvider(v as "auto" | "gemini" | "openai")
                      }
                    >
                      <SelectTrigger id="ai-provider" className="w-full">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="auto">Auto</SelectItem>
                        <SelectItem value="gemini">Gemini</SelectItem>
                        <SelectItem value="openai">OpenAI</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor="report-tone" className="text-xs">
                      Academic Tone
                    </Label>
                    <Select value={tone} onValueChange={(v) => v && setTone(v)}>
                      <SelectTrigger id="report-tone" className="w-full">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="formal_academic">Formal Academic</SelectItem>
                        <SelectItem value="technical_concise">Technical Concise</SelectItem>
                        <SelectItem value="engineering_detailed">
                          Engineering Detailed
                        </SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor="target-pages" className="text-xs">
                      Target Pages
                    </Label>
                    <Input
                      id="target-pages"
                      type="number"
                      min={5}
                      max={120}
                      value={targetPages}
                      onChange={(e) =>
                        setTargetPages(
                          Math.min(120, Math.max(5, Number(e.target.value) || 25))
                        )
                      }
                    />
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor="content-length" className="text-xs">
                      Chapter Length
                    </Label>
                    <Select
                      value={contentLength}
                      onValueChange={(v) => v && setContentLength(v)}
                    >
                      <SelectTrigger id="content-length" className="w-full">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="concise">Concise</SelectItem>
                        <SelectItem value="standard">Standard</SelectItem>
                        <SelectItem value="comprehensive">Comprehensive</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </div>

                <div className="space-y-1">
                  <Label htmlFor="writing-sample" className="text-xs">
                    Writing Sample (Optional Tone Reference)
                  </Label>
                  <Textarea
                    id="writing-sample"
                    rows={2}
                    value={writingSample}
                    onChange={(e) => setWritingSample(e.target.value)}
                    placeholder="Paste a short paragraph of your preferred academic style..."
                    className="text-xs"
                  />
                </div>
              </section>

              <section className="space-y-2.5 rounded-md border border-border bg-card p-4">
                <div className="flex items-center justify-between">
                  <h2 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
                    Chapter Outline
                  </h2>
                  {draft ? (
                    <div className="flex items-center gap-1.5">
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={handleAddSection}
                        className="h-7 px-2 text-xs"
                      >
                        <Plus className="mr-1 h-3 w-3" />
                        Add
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={busyAction !== null}
                        onClick={handleSaveOutline}
                        className="h-7 px-2 text-xs"
                      >
                        <Save className="mr-1 h-3 w-3" />
                        Save
                      </Button>
                    </div>
                  ) : null}
                </div>

                {!draft ? (
                  <p className="py-4 text-xs text-muted-foreground">
                    Click &quot;Generate Outline&quot; above to build an editable
                    chapter structure from your project brief and linked reference
                    templates.
                  </p>
                ) : (
                  <div className="max-h-96 space-y-1 overflow-y-auto pr-1">
                    {draft.chapters.map((chapter, idx) => {
                      const isSelected = chapter.id === activeChapter?.id;
                      return (
                        <div
                          key={chapter.id}
                          className={cn(
                            "flex items-center gap-1.5 rounded-sm px-2 py-1.5 text-xs transition-colors",
                            isSelected
                              ? "bg-accent font-medium text-accent-foreground"
                              : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
                          )}
                        >
                          <input
                            type="checkbox"
                            checked={chapter.include_in_report}
                            onChange={() => handleToggleChapterInclude(chapter.id)}
                            className="h-3.5 w-3.5 shrink-0 accent-primary"
                            aria-label={`Include ${chapter.title}`}
                          />
                          <button
                            type="button"
                            onClick={() => handleSelectChapter(chapter)}
                            className="flex min-w-0 flex-1 items-center gap-2 text-left"
                          >
                            <span className="font-mono text-[10px] text-muted-foreground">
                              {String(idx + 1).padStart(2, "0")}
                            </span>
                            <span className="truncate">{chapter.title}</span>
                          </button>
                          <span className="shrink-0 font-mono text-[10px] uppercase text-muted-foreground">
                            {chapter.status === "generating" ? "..." : chapter.status.slice(0, 4)}
                          </span>
                          <button
                            type="button"
                            onClick={() => handleRemoveChapter(chapter.id)}
                            className="shrink-0 text-muted-foreground hover:text-destructive"
                            aria-label={`Remove ${chapter.title}`}
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      );
                    })}
                  </div>
                )}

                {hasFailed && !isGenerating ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={handleRetryFailed}
                    className="w-full gap-1.5"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Retry Failed Chapters
                  </Button>
                ) : null}
              </section>
            </div>

            {/* Right Column: Chapter Preview & Editor */}
            <div className="space-y-4 lg:col-span-8">
              <div className="rounded-md border border-border bg-card">
                <div className="border-b border-border px-6 py-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.08em] text-muted-foreground">
                      <FileCode2 className="h-3.5 w-3.5" />
                      <span>
                        {draft ? `Status: ${draft.status}` : "No outline yet"}
                      </span>
                    </div>
                    {draft ? (
                      <span className="font-mono text-[11px] text-muted-foreground">
                        Tokens: {draft.total_prompt_tokens} in /{" "}
                        {draft.total_completion_tokens} out
                      </span>
                    ) : null}
                  </div>
                  <h2 className="mt-2 font-serif text-2xl font-medium tracking-tight text-foreground">
                    {title.trim() || "Untitled Project Report"}
                  </h2>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {author.trim() || "Author not specified"}
                    {institution.trim() ? ` · ${institution.trim()}` : ""}
                  </p>
                </div>

                {draft && draft.missing_info.length > 0 ? (
                  <div className="mx-6 mt-4 flex items-start gap-2.5 rounded-md border border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                    <div className="space-y-1">
                      <p className="font-medium text-foreground">
                        Missing Project Information (Flagged for Review):
                      </p>
                      <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">
                        {draft.missing_info.map((item, i) => (
                          <li key={i}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  </div>
                ) : null}

                {!activeChapter ? (
                  <div className="p-6 text-xs text-muted-foreground">
                    Generate an outline to preview and edit individual chapters.
                  </div>
                ) : (
                  <div className="space-y-4 p-6">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h3 className="text-base font-semibold text-foreground">
                          {activeChapter.title}
                        </h3>
                        <p className="font-mono text-[11px] text-muted-foreground">
                          Status: {activeChapter.status}
                          {activeChapter.error_message
                            ? ` — ${activeChapter.error_message}`
                            : ""}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={busyAction !== null || isGenerating}
                          onClick={handleRegenerateChapter}
                          className="gap-1.5"
                        >
                          {busyAction === "regen-chapter" ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <RefreshCw className="h-3.5 w-3.5" />
                          )}
                          Regenerate
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          disabled={busyAction !== null}
                          onClick={handleSaveChapterEdits}
                          className="gap-1.5"
                        >
                          <Save className="h-3.5 w-3.5" />
                          Save Edits
                        </Button>
                      </div>
                    </div>

                    <Separator />

                    {draft ? (
                      <DocumentEditorTools
                        workspaceType="project_report"
                        draftId={draft.id}
                        sectionId={activeChapter.id}
                        sectionTitle={activeChapter.title}
                        markdown={chapterMarkdown}
                        writingSample={writingSample}
                        provider={provider}
                        textareaRef={editorRef}
                        allSections={draft.chapters.filter((c) => c.include_in_report)}
                        onApplyMarkdown={(nextMd) => {
                          setChapterMarkdown(nextMd);
                          if (draft && activeChapter) {
                            void updateReportChapter(draft.id, activeChapter.id, nextMd).then(
                              syncDraftState
                            );
                          }
                        }}
                      />
                    ) : null}

                    <Textarea
                      ref={editorRef}
                      rows={14}
                      value={chapterMarkdown}
                      onChange={(e) => setChapterMarkdown(e.target.value)}
                      placeholder="Chapter content will appear here after generation, or type manually..."
                      className="resize-y font-sans text-sm leading-relaxed"
                    />

                    {activeChapter.mermaid_diagram ? (
                      <div className="space-y-1.5 rounded-sm border border-border bg-muted/30 p-3">
                        <p className="font-mono text-[11px] uppercase text-muted-foreground">
                          Grounded Mermaid Architecture Diagram
                        </p>
                        <pre className="overflow-x-auto font-mono text-xs text-foreground">
                          {activeChapter.mermaid_diagram}
                        </pre>
                      </div>
                    ) : null}

                    {activeChapter.placed_screenshots.length > 0 ? (
                      <div className="space-y-2">
                        <p className="font-mono text-[11px] uppercase text-muted-foreground">
                          Placed Figures
                        </p>
                        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                          {activeChapter.placed_screenshots.map((fig) => (
                            <div
                              key={fig.id}
                              className="rounded-sm border border-border p-2.5 text-xs"
                            >
                              <AuthenticatedImage
                                path={getScreenshotFilePath(fig.id)}
                                alt={fig.title}
                                className="mb-2 h-28 w-full rounded-sm border border-border object-cover"
                              />
                              <p className="font-medium text-foreground">
                                {fig.figure_label}: {fig.title}
                              </p>
                              <p className="text-[11px] text-muted-foreground">
                                {fig.caption}
                              </p>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </div>
                )}
              </div>
            </div>
          </div>
        </TabsContent>
      </Tabs>
    </div>
  );
}
