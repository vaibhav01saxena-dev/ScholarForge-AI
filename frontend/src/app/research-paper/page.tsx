"use client";

import * as React from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Check,
  FileDown,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  ScrollText,
  Sparkles,
  Square,
  Trash2,
} from "lucide-react";
import { PageHeader } from "@/components/shared/page-header";
import { DocumentEditorTools } from "@/components/shared/document-editor-tools";
import { ExportStepPanel } from "@/components/shared/export-step-panel";
import { ProjectAnalyzersPanel } from "@/components/shared/project-analyzers-panel";
import { ProjectBriefPanel } from "@/components/shared/project-brief-panel";
import { ResearchCitationsPanel } from "@/components/shared/research-citations-panel";
import { WorkflowStepper } from "@/components/shared/workflow-stepper";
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
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import {
  type AIStatusResponse,
  cancelPaperGeneration,
  createPaperOutline,
  getAIStatus,
  getLatestPaperDraft,
  getPaperDraft,
  type PaperDraftRecord,
  type PaperSectionRecord,
  type PaperValidationResponse,
  regeneratePaperSection,
  retryFailedPaperSections,
  startPaperGeneration,
  updatePaperOutline,
  updatePaperSection,
  validatePaperDraft,
} from "@/lib/api";
import { cn } from "@/lib/utils";

export default function ResearchPaperPage() {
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
  const [paperTitle, setPaperTitle] = React.useState("");
  const [authors, setAuthors] = React.useState("");
  const [keywords, setKeywords] = React.useState("");
  const [venueFormat, setVenueFormat] = React.useState("ieee");
  const [citationStyle, setCitationStyle] = React.useState("ieee");

  const [researchQuestions, setResearchQuestions] = React.useState("");
  const [datasets, setDatasets] = React.useState("");
  const [experimentalMethodology, setExperimentalMethodology] = React.useState("");
  const [userResults, setUserResults] = React.useState("");
  const [aiDisclosure, setAiDisclosure] = React.useState(true);

  const [aiStatus, setAiStatus] = React.useState<AIStatusResponse | null>(null);
  const [provider, setProvider] = React.useState<"auto" | "gemini" | "openai">("auto");
  const [draft, setDraft] = React.useState<PaperDraftRecord | null>(null);
  const [outlineDirty, setOutlineDirty] = React.useState(false);
  const [activeSectionId, setActiveSectionId] = React.useState<string | null>(null);
  const [sectionMarkdown, setSectionMarkdown] = React.useState("");
  const [busyAction, setBusyAction] = React.useState<string | null>(null);
  const [validation, setValidation] = React.useState<PaperValidationResponse | null>(
    null
  );
  const [statusMsg, setStatusMsg] = React.useState<string | null>(null);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const editorRef = React.useRef<HTMLTextAreaElement>(null);
  const loadSeqRef = React.useRef(0);

  React.useEffect(() => {
    getAIStatus()
      .then(setAiStatus)
      .catch(() => {});
  }, []);

  const syncDraftState = React.useCallback((nextDraft: PaperDraftRecord | null) => {
    setDraft(nextDraft);
    setOutlineDirty(false);
    if (!nextDraft) {
      setActiveSectionId(null);
      setSectionMarkdown("");
      setValidation(null);
      return;
    }
    setVenueFormat(nextDraft.venue_format);
    setCitationStyle(nextDraft.citation_style);
    setResearchQuestions(nextDraft.research_questions);
    setDatasets(nextDraft.datasets);
    setExperimentalMethodology(nextDraft.experimental_methodology);
    setUserResults(nextDraft.user_results);
    setKeywords(nextDraft.keywords);
    setAiDisclosure(nextDraft.ai_disclosure);
    setActiveSectionId((prev) => {
      const exists = nextDraft.sections.find((s) => s.id === prev);
      const chosen = exists ?? nextDraft.sections[0] ?? null;
      setSectionMarkdown(chosen ? chosen.content_markdown : "");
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
      ? getPaperDraft(requestedDraftId)
      : getLatestPaperDraft(activeProjectId);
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
        setErrorMsg(err instanceof Error ? err.message : "Unable to load research paper draft.");
      });
    return () => {
      active = false;
    };
  }, [activeProjectId, requestedDraftId, syncDraftState]);

  const activeSectionIdRef = React.useRef<string | null>(activeSectionId);
  React.useEffect(() => {
    activeSectionIdRef.current = activeSectionId;
  }, [activeSectionId]);

  // Poll sequentially while draft is actively generating (never overlapping)
  React.useEffect(() => {
    const draftId = draft?.id;
    const draftStatus = draft?.status;
    if (!draftId || draftStatus !== "generating") return;
    let cancelled = false;
    let timerId: number | undefined;

    const poll = async () => {
      try {
        const updated = await getPaperDraft(draftId);
        if (cancelled) return;
        const curSectionId = activeSectionIdRef.current;
        setDraft((prevDraft) => {
          if (curSectionId) {
            const sec = updated.sections.find((s) => s.id === curSectionId);
            if (sec) {
              const prevSaved = prevDraft?.sections.find((s) => s.id === curSectionId)?.content_markdown ?? "";
              setSectionMarkdown((prevMd) => (prevMd === prevSaved ? sec.content_markdown : prevMd));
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

  const activeSection: PaperSectionRecord | null = React.useMemo(
    () => draft?.sections.find((s) => s.id === activeSectionId) ?? null,
    [draft, activeSectionId]
  );

  const handleSelectSection = (sec: PaperSectionRecord) => {
    setActiveSectionId(sec.id);
    setSectionMarkdown(sec.content_markdown);
  };

  const handleSyncTopMeta = React.useCallback(
    (meta: {
      title: string;
      author: string;
      institution: string;
      venueFormat?: string;
      citationStyle?: string;
    }) => {
      if (meta.title !== undefined) setPaperTitle(meta.title);
      if (meta.author) setAuthors(meta.author);
      if (meta.venueFormat) setVenueFormat(meta.venueFormat);
      if (meta.citationStyle) setCitationStyle(meta.citationStyle);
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
      setErrorMsg("Save or select a research paper brief first.");
      return;
    }
    setBusyAction("outline");
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const created = await createPaperOutline({
        project_id: activeProjectId,
        venue_format: venueFormat,
        citation_style: citationStyle,
        research_questions: researchQuestions,
        datasets,
        experimental_methodology: experimentalMethodology,
        user_results: userResults,
        keywords,
        ai_disclosure: aiDisclosure,
      });
      syncDraftState(created);
      setStatusMsg(`Generated ${venueFormat.toUpperCase()} manuscript outline.`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create outline.");
    } finally {
      setBusyAction(null);
    }
  };

  const saveOutlineInternal = async (): Promise<PaperDraftRecord | null> => {
    if (!draft) return null;
    const updated = await updatePaperOutline(draft.id, {
      venue_format: venueFormat,
      citation_style: citationStyle,
      research_questions: researchQuestions,
      datasets,
      experimental_methodology: experimentalMethodology,
      user_results: userResults,
      keywords,
      ai_disclosure: aiDisclosure,
      expected_revision: draft.revision,
      sections: draft.sections.map((s) => ({
        id: s.id,
        section_key: s.section_key,
        title: s.title,
        include_in_paper: s.include_in_paper,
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
      setStatusMsg("Manuscript outline & parameters saved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save outline.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleAddSection = () => {
    if (!draft) return;
    const newSec: PaperSectionRecord = {
      id: `tmp-${Date.now()}`,
      draft_id: draft.id,
      order_index: draft.sections.length,
      section_key: `custom_${Date.now()}`,
      title: "Custom Section",
      include_in_paper: true,
      status: "pending",
      content_markdown: "",
      data_table_markdown: "",
      mermaid_chart: "",
      missing_flags: [],
      error_message: "",
      prompt_tokens: 0,
      completion_tokens: 0,
      updated_at: new Date().toISOString(),
    };
    setOutlineDirty(true);
    setDraft({ ...draft, sections: [...draft.sections, newSec] });
  };

  const handleToggleInclude = (secId: string) => {
    if (!draft) return;
    setOutlineDirty(true);
    setDraft({
      ...draft,
      sections: draft.sections.map((s) =>
        s.id === secId ? { ...s, include_in_paper: !s.include_in_paper } : s
      ),
    });
  };

  const handleRemoveSection = (secId: string) => {
    if (!draft) return;
    setOutlineDirty(true);
    setDraft({
      ...draft,
      sections: draft.sections.filter((s) => s.id !== secId),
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
      const hasCompleted = targetDraft.sections.some(
        (s) => s.include_in_paper && s.status === "completed" && s.content_markdown.trim()
      );
      let overwriteExisting = false;
      if (hasCompleted) {
        overwriteExisting = window.confirm(
          "Some sections already have completed content. Click OK to regenerate and overwrite them (prior versions are saved), or Cancel to generate only pending/incomplete sections."
        );
      }
      const started = await startPaperGeneration(targetDraft.id, provider, {
        overwrite_existing: overwriteExisting,
        expected_revision: targetDraft.revision,
      });
      syncDraftState(started);
      setStatusMsg("Section-wise manuscript generation started.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Generation failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCancel = async () => {
    if (!draft) return;
    try {
      const updated = await cancelPaperGeneration(draft.id);
      setDraft(updated);
      setStatusMsg("Cancellation requested.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Cancel failed.");
    }
  };

  const handleRetryFailed = async () => {
    if (!draft) return;
    setBusyAction("retry");
    setErrorMsg(null);
    try {
      const updated = await retryFailedPaperSections(draft.id, provider);
      syncDraftState(updated);
      setStatusMsg("Retrying failed sections.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Retry failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRegenerateSection = async () => {
    if (!draft || !activeSection) return;
    setBusyAction("regen-sec");
    setErrorMsg(null);
    try {
      const updated = await regeneratePaperSection(
        draft.id,
        activeSection.id,
        provider
      );
      syncDraftState(updated);
      setStatusMsg(`Regenerated "${activeSection.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Regeneration failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveSectionEdits = async () => {
    if (!draft || !activeSection) return;
    setBusyAction("save-sec");
    setErrorMsg(null);
    try {
      const updated = await updatePaperSection(
        draft.id,
        activeSection.id,
        sectionMarkdown,
        activeSection.revision
      );
      syncDraftState(updated);
      setStatusMsg(`Saved edits to "${activeSection.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Save failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleValidateManuscript = async () => {
    if (!draft) return;
    setBusyAction("validate");
    setErrorMsg(null);
    try {
      const res = await validatePaperDraft(draft.id, false);
      setValidation(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Validation failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const isGenerating = draft?.status === "generating";
  const hasFailed = Boolean(draft?.sections.some((s) => s.status === "failed"));
  const anyAiConfigured = Boolean(
    aiStatus?.gemini.configured || aiStatus?.openai.configured
  );
  const showMissingAiBanner = aiStatus !== null && !anyAiConfigured;
  const hasAnyOutput = Boolean(
    draft?.sections.some((s) => s.status === "completed")
  );
  const hasGenerated = draft?.status === "completed";
  const workflowSteps = [
    { id: "details", label: "Research Brief", completed: Boolean(activeProjectId && hasTitle) },
    { id: "citations", label: "Citations & Refs", completed: hasRefs, optional: true },
    { id: "evidence", label: "Supporting Evidence", completed: Boolean(activeProjectId), optional: true },
    { id: "manuscript", label: "Outline & Generate", completed: hasGenerated },
    { id: "export", label: hasAnyOutput && !hasGenerated ? "Review & Export (Draft)" : "Review & Export", completed: hasGenerated },
  ];
  const nextHint = !activeProjectId
    ? "Save your research brief"
    : !draft
      ? "Generate an automatic manuscript outline"
      : !hasAnyOutput
        ? "Click Generate Paper to draft sections with AI"
        : !hasGenerated
          ? "Generation incomplete — retry failed sections or export as draft"
          : "Review in Document Review Studio or export PDF, DOCX, or LaTeX";

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Research Paper Workspace"
        title={paperTitle.trim() || "Untitled Research Manuscript"}
        description="Discover and approve scholarly sources, configure venue formatting, draft sections, and export."
        actions={
          <>
            {hasGenerated && draft ? (
              <Link href={`/studio?workspace=research_paper&draftId=${draft.id}`}>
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
                onClick={handleCancel}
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
                  Generate Paper
                </Button>
              </>
            )}
          </>
        }
      />

      {showMissingAiBanner ? (
        <div className="rounded-md border border-border bg-card px-4 py-2.5 text-xs text-muted-foreground">
          AI drafting keys are not configured on the server yet. Crossref/OpenAlex
          citation search, deterministic bibliographies, manual writing, and export
          remain available.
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
            workspaceType="research_paper"
            selectedProjectId={activeProjectId}
            venueFormat={venueFormat}
            citationStyle={citationStyle}
            onActiveProjectChange={handleActiveProjectChange}
            onBriefStatusChange={handleBriefStatusChange}
            onSyncTopMeta={handleSyncTopMeta}
          />
        </TabsContent>

        <TabsContent value="citations">
          <ResearchCitationsPanel projectId={activeProjectId} />
        </TabsContent>

        <TabsContent value="evidence">
          <ProjectAnalyzersPanel
            workspaceType="research_paper"
            projectId={activeProjectId}
          />
        </TabsContent>

        <TabsContent value="export">
          <ExportStepPanel
            workspaceType="research_paper"
            draftId={draft?.id ?? null}
            documentTitle={paperTitle}
          />
        </TabsContent>

        <TabsContent value="manuscript">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Left Column: Venue, Research Inputs & Outline */}
            <div className="space-y-5 lg:col-span-4">
              <section className="space-y-3 rounded-md border border-border bg-card p-4">
                <h2 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
                  Manuscript Configuration
                </h2>

                <div className="grid grid-cols-2 gap-2.5">
                  <div className="space-y-1">
                    <Label htmlFor="venue-format" className="text-xs">
                      Venue Format
                    </Label>
                    <Select
                      value={venueFormat}
                      onValueChange={(val) => val && setVenueFormat(val)}
                    >
                      <SelectTrigger id="venue-format" className="w-full">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="ieee">IEEE</SelectItem>
                        <SelectItem value="acm">ACM SIGCONF</SelectItem>
                        <SelectItem value="apa">APA 7th</SelectItem>
                        <SelectItem value="lncs">Springer LNCS</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor="citation-style" className="text-xs">
                      Citation Style
                    </Label>
                    <Select
                      value={citationStyle}
                      onValueChange={(val) => val && setCitationStyle(val)}
                    >
                      <SelectTrigger id="citation-style" className="w-full">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="ieee">IEEE [1]</SelectItem>
                        <SelectItem value="apa">APA (Author, Year)</SelectItem>
                        <SelectItem value="acm">ACM Numeric</SelectItem>
                        <SelectItem value="lncs">LNCS Numeric</SelectItem>
                        <SelectItem value="bibtex">BibTeX Key</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2.5">
                  <div className="space-y-1">
                    <Label htmlFor="paper-provider" className="text-xs">
                      AI Provider
                    </Label>
                    <Select
                      value={provider}
                      onValueChange={(v) =>
                        v && setProvider(v as "auto" | "gemini" | "openai")
                      }
                    >
                      <SelectTrigger id="paper-provider" className="w-full">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="auto">Auto</SelectItem>
                        <SelectItem value="gemini">Gemini</SelectItem>
                        <SelectItem value="openai">OpenAI</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  <div className="flex items-end justify-between rounded-sm border border-border px-2.5 py-1.5">
                    <Label htmlFor="ai-disclosure" className="text-xs">
                      AI Disclosure
                    </Label>
                    <Switch
                      id="ai-disclosure"
                      checked={aiDisclosure}
                      onCheckedChange={setAiDisclosure}
                    />
                  </div>
                </div>

                <div className="space-y-1">
                  <Label htmlFor="paper-keywords" className="text-xs">
                    Index Terms / Keywords
                  </Label>
                  <Input
                    id="paper-keywords"
                    value={keywords}
                    onChange={(e) => setKeywords(e.target.value)}
                    placeholder="Comma-separated terms"
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor="paper-rqs" className="text-xs">
                    Research Questions
                  </Label>
                  <Textarea
                    id="paper-rqs"
                    rows={2}
                    value={researchQuestions}
                    onChange={(e) => setResearchQuestions(e.target.value)}
                    placeholder="RQ1: ... RQ2: ..."
                    className="text-xs"
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor="paper-datasets" className="text-xs">
                    Datasets &amp; Experimental Setup
                  </Label>
                  <Textarea
                    id="paper-datasets"
                    rows={2}
                    value={datasets}
                    onChange={(e) => setDatasets(e.target.value)}
                    placeholder="Dataset names, sample sizes, evaluation protocol..."
                    className="text-xs"
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor="paper-results" className="text-xs">
                    User-Supplied Results (e.g., Baseline: 78.4, Proposed: 86.2)
                  </Label>
                  <Textarea
                    id="paper-results"
                    rows={3}
                    value={userResults}
                    onChange={(e) => setUserResults(e.target.value)}
                    placeholder="One 'Metric: Value' per line for deterministic tables & charts..."
                    className="font-mono text-xs"
                  />
                </div>
              </section>

              <section className="space-y-2.5 rounded-md border border-border bg-card p-4">
                <div className="flex items-center justify-between">
                  <h2 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
                    Manuscript Outline
                  </h2>
                  {draft ? (
                    <div className="flex items-center gap-1">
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
                    Click &quot;Generate Outline&quot; above to build your{" "}
                    {venueFormat.toUpperCase()} manuscript structure.
                  </p>
                ) : (
                  <div className="max-h-80 space-y-1 overflow-y-auto pr-1">
                    {draft.sections.map((sec, idx) => {
                      const isSelected = sec.id === activeSection?.id;
                      return (
                        <div
                          key={sec.id}
                          className={cn(
                            "flex items-center gap-1.5 rounded-sm px-2 py-1.5 text-xs transition-colors",
                            isSelected
                              ? "bg-accent font-medium text-accent-foreground"
                              : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
                          )}
                        >
                          <input
                            type="checkbox"
                            checked={sec.include_in_paper}
                            onChange={() => handleToggleInclude(sec.id)}
                            className="h-3.5 w-3.5 shrink-0 accent-primary"
                            aria-label={`Include ${sec.title}`}
                          />
                          <button
                            type="button"
                            onClick={() => handleSelectSection(sec)}
                            className="flex min-w-0 flex-1 items-center gap-2 text-left"
                          >
                            <span className="font-mono text-[10px] text-muted-foreground">
                              {String(idx + 1).padStart(2, "0")}
                            </span>
                            <span className="truncate">{sec.title}</span>
                          </button>
                          <span className="shrink-0 font-mono text-[10px] uppercase text-muted-foreground">
                            {sec.status === "generating" ? "..." : sec.status.slice(0, 4)}
                          </span>
                          <button
                            type="button"
                            onClick={() => handleRemoveSection(sec.id)}
                            className="shrink-0 text-muted-foreground hover:text-destructive"
                            aria-label={`Remove ${sec.title}`}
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
                    Retry Failed Sections
                  </Button>
                ) : null}
              </section>
            </div>

            {/* Right Column: Section Preview & Editor */}
            <div className="lg:col-span-8">
              <div className="rounded-md border border-border bg-card">
                <div className="border-b border-border px-6 py-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.08em] text-muted-foreground">
                      <ScrollText className="h-3.5 w-3.5" />
                      {venueFormat.toUpperCase()} · {citationStyle.toUpperCase()} ·{" "}
                      {draft ? draft.status : "no draft"}
                    </span>
                    {draft ? (
                      <div className="flex items-center gap-2">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={busyAction !== null}
                          onClick={handleValidateManuscript}
                          className="h-7 px-2.5 text-xs"
                        >
                          {busyAction === "validate" ? (
                            <Loader2 className="mr-1 h-3 w-3 animate-spin" />
                          ) : null}
                          Validate Manuscript
                        </Button>
                        <span className="font-mono text-[11px] text-muted-foreground">
                          Tokens: {draft.total_prompt_tokens} in /{" "}
                          {draft.total_completion_tokens} out
                        </span>
                      </div>
                    ) : null}
                  </div>
                  <h2 className="mt-2 font-serif text-2xl font-medium tracking-tight text-foreground">
                    {paperTitle.trim() || "Untitled Research Manuscript"}
                  </h2>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {authors.trim() || "Authors not specified"}
                  </p>
                </div>

                {validation ? (
                  <div className="mx-6 mt-4 space-y-2.5 rounded-md border border-border bg-muted/30 p-4 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded-sm border border-border bg-background px-2 py-0.5 font-medium text-foreground">
                          Generation: {validation.generation_status}
                        </span>
                        <span
                          className={
                            validation.human_review_ready
                              ? "rounded-sm border border-primary/30 bg-primary/10 px-2 py-0.5 font-medium text-primary"
                              : "rounded-sm border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 font-medium text-amber-700 dark:text-amber-300"
                          }
                        >
                          Human Review:{" "}
                          {validation.human_review_ready ? "Ready" : "Incomplete"}
                        </span>
                        <span
                          className={
                            validation.submission_ready
                              ? "rounded-sm border border-primary/30 bg-primary/10 px-2 py-0.5 font-medium text-primary"
                              : "rounded-sm border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 font-medium text-amber-700 dark:text-amber-300"
                          }
                        >
                          Submission:{" "}
                          {validation.submission_ready
                            ? "Ready"
                            : "Unresolved Requirements"}
                        </span>
                      </div>
                      <span className="text-[11px] text-muted-foreground">
                        {validation.error_count} errors · {validation.warning_count} warnings ·{" "}
                        {validation.unresolved_review_flags} review markers
                      </span>
                    </div>
                    {validation.issues.length > 0 ? (
                      <ul className="space-y-1.5 text-muted-foreground">
                        {validation.issues.slice(0, 8).map((iss, idx) => {
                          const targetSec = draft?.sections.find(
                            (s) => s.section_key === iss.section_key
                          );
                          return (
                            <li key={idx} className="leading-relaxed">
                              <span className="mr-1.5 rounded-sm bg-muted px-1 py-0.5 text-[10px] font-medium uppercase text-foreground">
                                {iss.severity}
                              </span>
                              {targetSec ? (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setActiveSectionId(targetSec.id);
                                    setSectionMarkdown(targetSec.content_markdown);
                                  }}
                                  className="font-medium text-primary hover:underline"
                                >
                                  {iss.section_title || targetSec.title}
                                </button>
                              ) : iss.section_title ? (
                                <span className="font-medium text-foreground">
                                  {iss.section_title}
                                </span>
                              ) : null}
                              {iss.section_title || targetSec ? ": " : ""}
                              <span>{iss.message}</span>
                              {iss.suggestion ? (
                                <span className="text-foreground/80">
                                  {" "}
                                  — {iss.suggestion}
                                </span>
                              ) : null}
                            </li>
                          );
                        })}
                      </ul>
                    ) : (
                      <p className="text-muted-foreground">
                        No structural, evidence, or citation issues detected.
                      </p>
                    )}
                  </div>
                ) : null}

                {draft && draft.missing_info.length > 0 ? (
                  <div className="mx-6 mt-4 flex items-start gap-2.5 rounded-md border border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                    <div className="space-y-1">
                      <p className="font-medium text-foreground">
                        Missing Research Evidence (Flagged for Review):
                      </p>
                      <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">
                        {draft.missing_info.map((item, i) => (
                          <li key={i}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  </div>
                ) : null}

                {!activeSection ? (
                  <div className="p-6 text-xs text-muted-foreground">
                    Generate an outline to preview and edit individual manuscript
                    sections.
                  </div>
                ) : (
                  <div className="space-y-4 p-6">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h3 className="text-base font-semibold text-foreground">
                          {activeSection.title}
                        </h3>
                        <p className="font-mono text-[11px] text-muted-foreground">
                          Status: {activeSection.status}
                          {activeSection.error_message
                            ? ` — ${activeSection.error_message}`
                            : ""}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={busyAction !== null || isGenerating}
                          onClick={handleRegenerateSection}
                          className="gap-1.5"
                        >
                          {busyAction === "regen-sec" ? (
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
                          onClick={handleSaveSectionEdits}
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
                        workspaceType="research_paper"
                        draftId={draft.id}
                        sectionId={activeSection.id}
                        sectionTitle={activeSection.title}
                        markdown={sectionMarkdown}
                        provider={provider}
                        textareaRef={editorRef}
                        allSections={draft.sections.filter((s) => s.include_in_paper)}
                        onApplyMarkdown={(nextMd) => {
                          setSectionMarkdown(nextMd);
                          if (draft && activeSection) {
                            void updatePaperSection(draft.id, activeSection.id, nextMd).then(
                              syncDraftState
                            );
                          }
                        }}
                      />
                    ) : null}

                    <Textarea
                      ref={editorRef}
                      rows={14}
                      value={sectionMarkdown}
                      onChange={(e) => setSectionMarkdown(e.target.value)}
                      placeholder="Section content will appear here after generation, or type manually..."
                      className="resize-y font-sans text-sm leading-relaxed"
                    />

                    {activeSection.data_table_markdown ? (
                      <div className="space-y-1.5 rounded-sm border border-border bg-muted/30 p-3">
                        <p className="font-mono text-[11px] uppercase text-muted-foreground">
                          Deterministic Results Table (From Supplied Data)
                        </p>
                        <pre className="overflow-x-auto font-mono text-xs text-foreground">
                          {activeSection.data_table_markdown}
                        </pre>
                      </div>
                    ) : null}

                    {activeSection.mermaid_chart ? (
                      <div className="space-y-1.5 rounded-sm border border-border bg-muted/30 p-3">
                        <p className="font-mono text-[11px] uppercase text-muted-foreground">
                          Grounded Chart (From Supplied Data)
                        </p>
                        <pre className="overflow-x-auto font-mono text-xs text-foreground">
                          {activeSection.mermaid_chart}
                        </pre>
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
