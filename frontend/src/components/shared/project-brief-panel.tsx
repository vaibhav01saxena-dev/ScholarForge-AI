"use client";

import * as React from "react";
import { useAuth } from "@/components/auth-provider";
import {
  BookOpen,
  Check,
  FileUp,
  FolderPlus,
  Loader2,
  Save,
  Trash2,
} from "lucide-react";
import {
  createProject,
  deleteProject,
  deleteSupportingDoc,
  listProjects,
  listReferences,
  type ProjectPayload,
  type ProjectRecord,
  type ReferenceDocument,
  updateProject,
  uploadSupportingDoc,
  type WorkspaceType,
} from "@/lib/api";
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
import { Textarea } from "@/components/ui/textarea";

interface ProjectBriefPanelProps {
  workspaceType: WorkspaceType;
  selectedProjectId?: string | null;
  venueFormat?: string;
  citationStyle?: string;
  reportTemplate?: string;
  onActiveProjectChange?: (projectId: string | null) => void;
  onBriefStatusChange?: (status: { hasTitle: boolean; hasRefs: boolean }) => void;
  onSyncTopMeta?: (meta: {
    title: string;
    author: string;
    institution: string;
    venueFormat?: string;
    citationStyle?: string;
    reportTemplate?: string;
  }) => void;
}

const EMPTY_FORM: Omit<ProjectPayload, "workspace_type"> = {
  title: "",
  description: "",
  objectives: "",
  problem_statement: "",
  tech_stack: "",
  implemented_features: "",
  student_name: "",
  student_id: "",
  university: "",
  department: "",
  supervisor_name: "",
  custom_instructions: "",
  venue_format: "ieee",
  citation_style: "ieee",
  report_template: "engineering-capstone",
  reference_ids: [],
};

interface CachedBriefEntry {
  form: Omit<ProjectPayload, "workspace_type">;
  baseUpdatedAt: string;
}

const UNSAVED_BRIEF_CACHE = new Map<string, CachedBriefEntry>();

function readCachedBrief(key: string): CachedBriefEntry | null {
  const mem = UNSAVED_BRIEF_CACHE.get(key);
  if (mem) return mem;
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as CachedBriefEntry;
    if (parsed && parsed.form && typeof parsed.baseUpdatedAt === "string") {
      UNSAVED_BRIEF_CACHE.set(key, parsed);
      return parsed;
    }
  } catch {
    // Ignore storage access errors in restricted browser contexts
  }
  return null;
}

function writeCachedBrief(key: string, entry: CachedBriefEntry) {
  UNSAVED_BRIEF_CACHE.set(key, entry);
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(key, JSON.stringify(entry));
  } catch {
    // Ignore quota or storage denial errors
  }
}

function deleteCachedBrief(key: string) {
  UNSAVED_BRIEF_CACHE.delete(key);
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(key);
  } catch {
    // Ignore storage errors
  }
}

export function clearUnsavedBriefCache() {
  UNSAVED_BRIEF_CACHE.clear();
  if (typeof window === "undefined") return;
  try {
    for (let i = window.sessionStorage.length - 1; i >= 0; i--) {
      const k = window.sessionStorage.key(i);
      if (k && k.startsWith("sf-brief:")) {
        window.sessionStorage.removeItem(k);
      }
    }
  } catch {
    // Ignore storage errors
  }
}

export function ProjectBriefPanel({
  workspaceType,
  selectedProjectId,
  venueFormat = "ieee",
  citationStyle = "ieee",
  reportTemplate = "engineering-capstone",
  onActiveProjectChange,
  onBriefStatusChange,
  onSyncTopMeta,
}: ProjectBriefPanelProps) {
  const { user } = useAuth();
  const userKey = user?.id || "anon";
  const storageKeyFor = React.useCallback(
    (pid: string) => `sf-brief:${userKey}:${workspaceType}:${pid}`,
    [userKey, workspaceType]
  );
  const [projects, setProjects] = React.useState<ProjectRecord[]>([]);
  const [activeId, setActiveId] = React.useState<string>(selectedProjectId || "new");
  const [form, setFormState] = React.useState<Omit<ProjectPayload, "workspace_type">>({
    ...EMPTY_FORM,
    venue_format: venueFormat,
    citation_style: citationStyle,
    report_template: reportTemplate,
  });
  const [dirty, setDirty] = React.useState(false);
  const setForm: typeof setFormState = React.useCallback((updater) => {
    setDirty(true);
    setFormState(updater);
  }, []);
  const [references, setReferences] = React.useState<ReferenceDocument[]>([]);
  const [supportingDocs, setSupportingDocs] = React.useState<
    ProjectRecord["supporting_docs"]
  >([]);
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [uploadProgress, setUploadProgress] = React.useState<number | null>(null);
  const [statusMsg, setStatusMsg] = React.useState<string | null>(null);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const selectedProjectIdRef = React.useRef(selectedProjectId);
  React.useEffect(() => {
    selectedProjectIdRef.current = selectedProjectId;
  }, [selectedProjectId]);

  React.useEffect(() => {
    let active = true;
    Promise.all([listProjects(workspaceType), listReferences(workspaceType)])
      .then(([projList, refList]) => {
        if (!active) return;
        setProjects(projList);
        setReferences(refList);

        const cachedNewOnMount = readCachedBrief(storageKeyFor("new"));
        if (projList.length > 0 && !(selectedProjectIdRef.current === null && cachedNewOnMount)) {
          const initialId = selectedProjectIdRef.current;
          const preferred =
            (initialId && projList.find((p) => p.id === initialId)) ||
            projList[0];
          setActiveId(preferred.id);
          onActiveProjectChange?.(preferred.id);
          const cachedEntry = readCachedBrief(storageKeyFor(preferred.id));
          const restoredForm =
            cachedEntry && cachedEntry.baseUpdatedAt === preferred.updated_at
              ? cachedEntry.form
              : null;
          setDirty(Boolean(restoredForm));
          if (restoredForm) {
            setStatusMsg("Restored unsaved brief changes from this browser session.");
          }
          setFormState(
            restoredForm ?? {
              title: preferred.title,
              description: preferred.description,
              objectives: preferred.objectives,
              problem_statement: preferred.problem_statement,
              tech_stack: preferred.tech_stack,
              implemented_features: preferred.implemented_features,
              student_name: preferred.student_name,
              student_id: preferred.student_id,
              university: preferred.university,
              department: preferred.department,
              supervisor_name: preferred.supervisor_name,
              custom_instructions: preferred.custom_instructions,
              venue_format: preferred.venue_format,
              citation_style: preferred.citation_style,
              report_template: preferred.report_template,
              reference_ids: preferred.reference_ids,
            }
          );
          setSupportingDocs(preferred.supporting_docs);
          onBriefStatusChange?.({
            hasTitle: Boolean((restoredForm?.title ?? preferred.title).trim()),
            hasRefs: (restoredForm?.reference_ids ?? preferred.reference_ids).length > 0,
          });
          onSyncTopMeta?.({
            title: restoredForm?.title ?? preferred.title,
            author: restoredForm?.student_name ?? preferred.student_name,
            institution: [
              restoredForm?.department ?? preferred.department,
              restoredForm?.university ?? preferred.university,
            ]
              .filter(Boolean)
              .join(", "),
            venueFormat: preferred.venue_format,
            citationStyle: preferred.citation_style,
            reportTemplate: preferred.report_template,
          });
        } else {
          const cachedNew = readCachedBrief(storageKeyFor("new"))?.form ?? null;
          if (cachedNew) {
            setFormState(cachedNew);
            setDirty(true);
            setStatusMsg("Restored unsaved brief changes from this browser session.");
          }
        }
      })
      .catch((err) => {
        if (!active) return;
        setErrorMsg(
          err instanceof Error
            ? err.message
            : "Unable to connect to backend. Start FastAPI on port 8000."
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [workspaceType, storageKeyFor, onSyncTopMeta, onActiveProjectChange, onBriefStatusChange]);

  React.useEffect(() => {
    if (!dirty) return;
    const activeProj = projects.find((p) => p.id === activeId);
    writeCachedBrief(storageKeyFor(activeId), {
      form,
      baseUpdatedAt: activeProj?.updated_at ?? "",
    });
  }, [dirty, form, activeId, projects, storageKeyFor]);

  const handleDiscardRecovered = () => {
    deleteCachedBrief(storageKeyFor(activeId));
    setDirty(false);
    setStatusMsg("Discarded unsaved local changes.");
    if (activeId === "new") {
      setFormState({
        ...EMPTY_FORM,
        venue_format: venueFormat,
        citation_style: citationStyle,
        report_template: reportTemplate,
      });
    } else {
      const found = projects.find((p) => p.id === activeId);
      if (found) {
        setFormState({
          title: found.title,
          description: found.description,
          objectives: found.objectives,
          problem_statement: found.problem_statement,
          tech_stack: found.tech_stack,
          implemented_features: found.implemented_features,
          student_name: found.student_name,
          student_id: found.student_id,
          university: found.university,
          department: found.department,
          supervisor_name: found.supervisor_name,
          custom_instructions: found.custom_instructions,
          venue_format: found.venue_format,
          citation_style: found.citation_style,
          report_template: found.report_template,
          reference_ids: found.reference_ids,
        });
      }
    }
  };

  const handleSelectProject = (id: string) => {
    setStatusMsg(null);
    setErrorMsg(null);
    if (id === "new") {
      setActiveId("new");
      onActiveProjectChange?.(null);
      const restoredNew = readCachedBrief(storageKeyFor("new"))?.form ?? null;
      setDirty(Boolean(restoredNew));
      setFormState(
        restoredNew ?? {
          ...EMPTY_FORM,
          venue_format: venueFormat,
          citation_style: citationStyle,
          report_template: reportTemplate,
        }
      );
      setSupportingDocs([]);
      onBriefStatusChange?.({ hasTitle: Boolean(restoredNew?.title.trim()), hasRefs: Boolean(restoredNew?.reference_ids.length) });
      onSyncTopMeta?.({ title: restoredNew?.title ?? "", author: restoredNew?.student_name ?? "", institution: "" });
      return;
    }
    const found = projects.find((p) => p.id === id);
    if (!found) return;
    setActiveId(found.id);
    onActiveProjectChange?.(found.id);
    const cachedEntry = readCachedBrief(storageKeyFor(found.id));
    const restoredExisting =
      cachedEntry && cachedEntry.baseUpdatedAt === found.updated_at
        ? cachedEntry.form
        : null;
    setDirty(Boolean(restoredExisting));
    setFormState(
      restoredExisting ?? {
        title: found.title,
        description: found.description,
        objectives: found.objectives,
        problem_statement: found.problem_statement,
        tech_stack: found.tech_stack,
        implemented_features: found.implemented_features,
        student_name: found.student_name,
        student_id: found.student_id,
        university: found.university,
        department: found.department,
        supervisor_name: found.supervisor_name,
        custom_instructions: found.custom_instructions,
        venue_format: found.venue_format,
        citation_style: found.citation_style,
        report_template: found.report_template,
        reference_ids: found.reference_ids,
      }
    );
    setSupportingDocs(found.supporting_docs);
    onBriefStatusChange?.({
      hasTitle: Boolean(found.title.trim()),
      hasRefs: found.reference_ids.length > 0,
    });
    onSyncTopMeta?.({
      title: found.title,
      author: found.student_name,
      institution: [found.department, found.university].filter(Boolean).join(", "),
      venueFormat: found.venue_format,
      citationStyle: found.citation_style,
      reportTemplate: found.report_template,
    });
  };

  const handleSave = async () => {
    if (saving) return;
    if (!form.title.trim()) {
      setErrorMsg("Project title is required.");
      return;
    }
    setSaving(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const payload: ProjectPayload = {
        ...form,
        title: form.title.trim(),
        workspace_type: workspaceType,
        venue_format: venueFormat,
        citation_style: citationStyle,
        report_template: reportTemplate,
      };
      let saved: ProjectRecord;
      if (activeId === "new") {
        saved = await createProject(payload);
        setProjects((prev) => [saved, ...prev]);
        setActiveId(saved.id);
        onActiveProjectChange?.(saved.id);
        deleteCachedBrief(storageKeyFor("new"));
      } else {
        saved = await updateProject(activeId, payload);
        setProjects((prev) => prev.map((p) => (p.id === saved.id ? saved : p)));
        deleteCachedBrief(storageKeyFor(saved.id));
      }
      setDirty(false);
      setSupportingDocs(saved.supporting_docs);
      onBriefStatusChange?.({
        hasTitle: Boolean(saved.title.trim()),
        hasRefs: saved.reference_ids.length > 0,
      });
      onSyncTopMeta?.({
        title: saved.title,
        author: saved.student_name,
        institution: [saved.department, saved.university].filter(Boolean).join(", "),
        venueFormat: saved.venue_format,
        citationStyle: saved.citation_style,
        reportTemplate: saved.report_template,
      });
      setStatusMsg("Project details saved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save project.");
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteProject = async () => {
    if (activeId === "new" || saving) return;
    setSaving(true);
    setErrorMsg(null);
    try {
      const deletedId = activeId;
      await deleteProject(deletedId);
      UNSAVED_BRIEF_CACHE.delete(storageKeyFor(deletedId));
      setDirty(false);
      const remaining = projects.filter((p) => p.id !== activeId);
      setProjects(remaining);
      if (remaining.length > 0) {
        handleSelectProject(remaining[0].id);
      } else {
        handleSelectProject("new");
      }
      setStatusMsg("Project deleted.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to delete project.");
    } finally {
      setSaving(false);
    }
  };

  const toggleReference = (refId: string) => {
    setForm((prev) => {
      const exists = prev.reference_ids.includes(refId);
      return {
        ...prev,
        reference_ids: exists
          ? prev.reference_ids.filter((id) => id !== refId)
          : [...prev.reference_ids, refId],
      };
    });
  };

  const handleSupportingUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (activeId === "new") {
      setErrorMsg("Save the project brief first before attaching supporting files.");
      e.target.value = "";
      return;
    }
    setErrorMsg(null);
    setUploadProgress(0);
    try {
      const doc = await uploadSupportingDoc(activeId, file, "", (pct) =>
        setUploadProgress(pct)
      );
      setSupportingDocs((prev) => [doc, ...prev]);
      setStatusMsg(`Attached "${doc.original_filename}".`);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Supporting file upload failed."
      );
    } finally {
      setUploadProgress(null);
      e.target.value = "";
    }
  };

  const handleDeleteSupporting = async (docId: string) => {
    if (activeId === "new") return;
    try {
      await deleteSupportingDoc(activeId, docId);
      setSupportingDocs((prev) => prev.filter((d) => d.id !== docId));
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to remove supporting file."
      );
    }
  };

  return (
    <div className="space-y-5">
      {/* Project Selector & Save Bar */}
      <div className="flex flex-col gap-3 rounded-md border border-border bg-card p-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-1 items-center gap-2">
          <Select value={activeId} onValueChange={(v) => v && handleSelectProject(v)}>
            <SelectTrigger className="w-full sm:w-72" aria-label="Select project">
              <SelectValue placeholder="Select saved project" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="new">+ New Project Brief</SelectItem>
              {projects.map((p) => (
                <SelectItem key={p.id} value={p.id}>
                  {p.title.trim() || `Untitled (${p.id})`}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Button
            variant="ghost"
            size="sm"
            onClick={() => handleSelectProject("new")}
            title="New project brief"
            className="gap-1.5"
          >
            <FolderPlus className="h-3.5 w-3.5" />
            New
          </Button>
          {dirty ? (
            <Button
              variant="outline"
              size="sm"
              onClick={handleDiscardRecovered}
              title="Discard unsaved changes"
            >
              Discard Unsaved
            </Button>
          ) : null}
        </div>

        <div className="flex items-center gap-2">
          {activeId !== "new" ? (
            <Button
              variant="outline"
              size="sm"
              onClick={handleDeleteProject}
              disabled={saving}
              className="gap-1.5 text-destructive hover:text-destructive"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Delete
            </Button>
          ) : null}
          <Button size="sm" onClick={handleSave} disabled={saving || loading} className="gap-1.5">
            {saving ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Save className="h-3.5 w-3.5" />
            )}
            {activeId === "new" ? "Create & Save" : "Save Brief"}
          </Button>
        </div>
      </div>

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

      {/* Form Fields */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <div className="space-y-4 rounded-md border border-border bg-card p-5">
          <h3 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
            Project Scope & Technical Details
          </h3>

          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor={`${workspaceType}-title`} className="text-xs">
                Title
              </Label>
              <Input
                id={`${workspaceType}-title`}
                value={form.title}
                onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
                placeholder="Project or manuscript title"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={`${workspaceType}-desc`} className="text-xs">
                Description
              </Label>
              <Textarea
                id={`${workspaceType}-desc`}
                rows={3}
                value={form.description}
                onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
                placeholder="Concise summary of the project or research..."
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={`${workspaceType}-problem`} className="text-xs">
                Problem Statement
              </Label>
              <Textarea
                id={`${workspaceType}-problem`}
                rows={3}
                value={form.problem_statement}
                onChange={(e) =>
                  setForm((f) => ({ ...f, problem_statement: e.target.value }))
                }
                placeholder="Core problem or research gap addressed..."
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={`${workspaceType}-objectives`} className="text-xs">
                Objectives
              </Label>
              <Textarea
                id={`${workspaceType}-objectives`}
                rows={3}
                value={form.objectives}
                onChange={(e) => setForm((f) => ({ ...f, objectives: e.target.value }))}
                placeholder="Key deliverables or hypotheses..."
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={`${workspaceType}-stack`} className="text-xs">
                Technology Stack / Methodology
              </Label>
              <Input
                id={`${workspaceType}-stack`}
                value={form.tech_stack}
                onChange={(e) => setForm((f) => ({ ...f, tech_stack: e.target.value }))}
                placeholder="e.g., Next.js, FastAPI, PyMuPDF, SQLite"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={`${workspaceType}-features`} className="text-xs">
                Implemented Features / Findings
              </Label>
              <Textarea
                id={`${workspaceType}-features`}
                rows={3}
                value={form.implemented_features}
                onChange={(e) =>
                  setForm((f) => ({ ...f, implemented_features: e.target.value }))
                }
                placeholder="List implemented modules, experiments, or outcomes..."
              />
            </div>
          </div>
        </div>

        <div className="space-y-5">
          {/* Academic Attribution (Progressive Disclosure) */}
          <details className="group rounded-md border border-border bg-card p-5" open>
            <summary className="cursor-pointer list-none font-medium text-sm text-foreground">
              <div className="flex items-center justify-between">
                <span>Author, Institution &amp; Instructions</span>
                <span className="text-xs font-normal text-muted-foreground">
                  Optional details
                </span>
              </div>
            </summary>

            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor={`${workspaceType}-student`} className="text-xs">
                  Student / Author Name(s)
                </Label>
                <Input
                  id={`${workspaceType}-student`}
                  value={form.student_name}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, student_name: e.target.value }))
                  }
                  placeholder="Full name(s)"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor={`${workspaceType}-sid`} className="text-xs">
                  Student / Roll ID
                </Label>
                <Input
                  id={`${workspaceType}-sid`}
                  value={form.student_id}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, student_id: e.target.value }))
                  }
                  placeholder="Optional ID"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor={`${workspaceType}-univ`} className="text-xs">
                  University / Institution
                </Label>
                <Input
                  id={`${workspaceType}-univ`}
                  value={form.university}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, university: e.target.value }))
                  }
                  placeholder="Institution name"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor={`${workspaceType}-dept`} className="text-xs">
                  Department
                </Label>
                <Input
                  id={`${workspaceType}-dept`}
                  value={form.department}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, department: e.target.value }))
                  }
                  placeholder="Department"
                />
              </div>
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor={`${workspaceType}-sup`} className="text-xs">
                  Supervisor / Advisor
                </Label>
                <Input
                  id={`${workspaceType}-sup`}
                  value={form.supervisor_name}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, supervisor_name: e.target.value }))
                  }
                  placeholder="Faculty supervisor name"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={`${workspaceType}-instructions`} className="text-xs">
                Custom Formatting / Writing Instructions
              </Label>
              <Textarea
                id={`${workspaceType}-instructions`}
                rows={3}
                value={form.custom_instructions}
                onChange={(e) =>
                  setForm((f) => ({ ...f, custom_instructions: e.target.value }))
                }
                placeholder="Target tone, chapter constraints, or advisor guidelines..."
              />
            </div>
          </details>

          {/* Associated Reference Templates */}
          <div className="space-y-3 rounded-md border border-border bg-card p-5">
            <div className="flex items-center justify-between">
              <h3 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
                Associated Reference Templates
              </h3>
              <span className="font-mono text-[11px] text-muted-foreground">
                {form.reference_ids.length} linked
              </span>
            </div>
            <p className="text-xs text-muted-foreground">
              Select uploaded PDFs to use for structural and formatting guidance.
            </p>

            {references.length === 0 ? (
              <p className="rounded-sm border border-dashed border-border px-3 py-3 text-xs text-muted-foreground">
                No reference PDFs uploaded yet. Upload PDFs in Reference Library.
              </p>
            ) : (
              <div className="max-h-44 space-y-1.5 overflow-y-auto pr-1">
                {references.map((ref) => {
                  const checked = form.reference_ids.includes(ref.id);
                  return (
                    <label
                      key={ref.id}
                      className="flex cursor-pointer items-center justify-between rounded-sm border border-border px-3 py-2 text-xs hover:bg-muted/50"
                    >
                      <div className="flex items-center gap-2 truncate">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleReference(ref.id)}
                          className="h-3.5 w-3.5 accent-primary"
                        />
                        <BookOpen className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                        <span className="truncate font-medium text-foreground">
                          {ref.original_filename}
                        </span>
                      </div>
                      <span className="ml-2 shrink-0 font-mono text-[11px] text-muted-foreground">
                        {ref.page_count}p · {ref.template_profile.detected_sections.length} sec
                      </span>
                    </label>
                  );
                })}
              </div>
            )}
          </div>

          {/* Supporting Documents */}
          <div className="space-y-3 rounded-md border border-border bg-card p-5">
            <div className="flex items-center justify-between">
              <h3 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
                Supporting Documents
              </h3>
              <div>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.txt,.md,.docx,.png,.jpg,.jpeg"
                  onChange={handleSupportingUpload}
                  className="hidden"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={activeId === "new" || uploadProgress !== null}
                  onClick={() => fileInputRef.current?.click()}
                  className="gap-1.5"
                >
                  <FileUp className="h-3.5 w-3.5" />
                  {uploadProgress !== null ? `Uploading ${uploadProgress}%` : "Attach File"}
                </Button>
              </div>
            </div>
            <Separator />
            {supportingDocs.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                {activeId === "new"
                  ? "Save the project brief first to attach isolated supporting files (.pdf, .txt, .md, .docx, images)."
                  : "No supporting files attached to this project."}
              </p>
            ) : (
              <ul className="space-y-1.5">
                {supportingDocs.map((doc) => (
                  <li
                    key={doc.id}
                    className="flex items-center justify-between rounded-sm border border-border px-3 py-2 text-xs"
                  >
                    <span className="truncate font-medium text-foreground">
                      {doc.original_filename}
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {(doc.file_size / 1024).toFixed(1)} KB
                      </span>
                      <button
                        type="button"
                        onClick={() => handleDeleteSupporting(doc.id)}
                        className="text-muted-foreground hover:text-destructive"
                        aria-label={`Delete ${doc.original_filename}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
