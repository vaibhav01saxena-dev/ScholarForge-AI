"use client";

import * as React from "react";
import Link from "next/link";
import {
  Check,
  Copy,
  ExternalLink,
  FileCode2,
  Files,
  Loader2,
  Pencil,
  ScrollText,
  Search,
  Trash2,
} from "lucide-react";
import { EmptyState } from "@/components/shared/empty-state";
import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  deleteSavedDocument,
  duplicateSavedDocument,
  listSavedDocuments,
  renameSavedDocument,
  type SavedDocumentSummary,
} from "@/lib/api";

export default function DocumentsPage() {
  const [docs, setDocs] = React.useState<SavedDocumentSummary[]>([]);
  const [filter, setFilter] = React.useState<"all" | "project_report" | "research_paper">(
    "all"
  );
  const [query, setQuery] = React.useState("");
  const [loading, setLoading] = React.useState(true);
  const [loadFailed, setLoadFailed] = React.useState(false);
  const [reloadTick, setReloadTick] = React.useState(0);
  const [renamingId, setRenamingId] = React.useState<string | null>(null);
  const [renameText, setRenameText] = React.useState("");
  const [busyDraftId, setBusyDraftId] = React.useState<string | null>(null);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const [statusMsg, setStatusMsg] = React.useState<string | null>(null);

  React.useEffect(() => {
    let active = true;
    listSavedDocuments()
      .then((rows) => {
        if (active) {
          setDocs(rows);
          setErrorMsg(null);
        }
      })
      .catch((err) => {
        if (active) {
          setLoadFailed(true);
          setErrorMsg(
            err instanceof Error
              ? err.message
              : "Unable to load saved documents from backend."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [reloadTick]);

  const filtered = React.useMemo(() => {
    return docs.filter((d) => {
      if (filter !== "all" && d.workspace_type !== filter) return false;
      const q = query.trim().toLowerCase();
      if (!q) return true;
      return d.title.toLowerCase().includes(q) || d.status.toLowerCase().includes(q);
    });
  }, [docs, filter, query]);

  const handleRename = async (doc: SavedDocumentSummary) => {
    const clean = renameText.trim();
    if (!clean) {
      setErrorMsg("Document title cannot be empty.");
      return;
    }
    if (busyDraftId) return;
    setBusyDraftId(doc.draft_id);
    setErrorMsg(null);
    try {
      const updated = await renameSavedDocument(
        doc.workspace_type,
        doc.draft_id,
        clean
      );
      setDocs((prev) =>
        prev.map((d) => (d.draft_id === updated.draft_id ? updated : d))
      );
      setRenamingId(null);
      setStatusMsg(`Renamed to "${updated.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Rename failed.");
    } finally {
      setBusyDraftId(null);
    }
  };

  const handleDuplicate = async (doc: SavedDocumentSummary) => {
    if (busyDraftId) return;
    setBusyDraftId(doc.draft_id);
    setErrorMsg(null);
    try {
      const dup = await duplicateSavedDocument(doc.workspace_type, doc.draft_id);
      setDocs((prev) => [dup, ...prev]);
      setStatusMsg(`Duplicated "${doc.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Duplicate failed.");
    } finally {
      setBusyDraftId(null);
    }
  };

  const handleDelete = async (doc: SavedDocumentSummary) => {
    setErrorMsg(null);
    try {
      await deleteSavedDocument(doc.workspace_type, doc.draft_id);
      setDocs((prev) => prev.filter((d) => d.draft_id !== doc.draft_id));
      setStatusMsg(`Deleted "${doc.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Library"
        title="My Documents"
        description="Manage saved project reports and research paper drafts with open, rename, duplicate, and delete actions."
        actions={
          <div className="flex items-center gap-2">
            <Link href="/project-report">
              <Button variant="outline" size="sm" className="gap-1.5">
                <FileCode2 className="h-3.5 w-3.5" />
                New Report
              </Button>
            </Link>
            <Link href="/research-paper">
              <Button size="sm" className="gap-1.5">
                <ScrollText className="h-3.5 w-3.5" />
                New Paper
              </Button>
            </Link>
          </div>
        }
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

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <Tabs
          value={filter}
          onValueChange={(val) => {
            if (
              val === "all" ||
              val === "project_report" ||
              val === "research_paper"
            ) {
              setFilter(val);
            }
          }}
        >
          <TabsList>
            <TabsTrigger value="all">All Documents</TabsTrigger>
            <TabsTrigger value="project_report">Project Reports</TabsTrigger>
            <TabsTrigger value="research_paper">Research Papers</TabsTrigger>
          </TabsList>
        </Tabs>

        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-muted-foreground" />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter by title..."
            className="pl-8"
            aria-label="Filter documents"
          />
        </div>
      </div>

      {loading ? (
        <div className="flex items-center justify-center rounded-md border border-border bg-card py-12 text-xs text-muted-foreground">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          Loading saved documents...
        </div>
      ) : loadFailed ? (
        <div role="alert" className="flex flex-col items-center justify-center gap-3 rounded-md border border-border bg-card py-12 text-xs text-muted-foreground">
          <span>{errorMsg || "Unable to load saved documents."}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => { setLoading(true); setLoadFailed(false); setReloadTick((n) => n + 1); }}>
            Retry
          </Button>
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Files}
          title="No saved drafts yet"
          description="Generate an outline in the Project Report or Research Paper workspace to create persistent drafts."
          action={
            <div className="flex flex-wrap items-center justify-center gap-2">
              <Link href="/project-report">
                <Button variant="outline" size="sm">
                  Open Project Report
                </Button>
              </Link>
              <Link href="/research-paper">
                <Button variant="outline" size="sm">
                  Open Research Paper
                </Button>
              </Link>
            </div>
          }
        />
      ) : (
        <div className="divide-y divide-border rounded-md border border-border bg-card">
          {filtered.map((doc) => {
            const studioHref = `/studio?workspace=${doc.workspace_type}&draftId=${encodeURIComponent(doc.draft_id)}`;
            const workspaceHref =
              doc.workspace_type === "project_report"
                ? `/project-report?projectId=${encodeURIComponent(doc.project_id)}&draftId=${encodeURIComponent(doc.draft_id)}`
                : `/research-paper?projectId=${encodeURIComponent(doc.project_id)}&draftId=${encodeURIComponent(doc.draft_id)}`;
            const isRenaming = renamingId === doc.draft_id;
            const isBusy = busyDraftId === doc.draft_id;
            return (
              <div
                key={doc.draft_id}
                className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="min-w-0 space-y-1">
                  {isRenaming ? (
                    <div className="flex items-center gap-2">
                      <Input
                        value={renameText}
                        onChange={(e) => setRenameText(e.target.value)}
                        className="h-7 w-64 text-xs"
                      />
                      <Button
                        type="button"
                        size="sm"
                        onClick={() => handleRename(doc)}
                        className="h-7 px-2 text-xs"
                      >
                        Save
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => setRenamingId(null)}
                        className="h-7 px-2 text-xs"
                      >
                        Cancel
                      </Button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-2">
                      {doc.workspace_type === "project_report" ? (
                        <FileCode2 className="h-4 w-4 shrink-0 text-primary" />
                      ) : (
                        <ScrollText className="h-4 w-4 shrink-0 text-primary" />
                      )}
                      <span className="truncate text-sm font-medium text-foreground">
                        {doc.title}
                      </span>
                    </div>
                  )}

                  <p className="font-mono text-[11px] text-muted-foreground">
                    {doc.workspace_type === "project_report"
                      ? "Project Report"
                      : "Research Paper"}{" "}
                    · {doc.completed_count}/{doc.section_count} sections ·{" "}
                    {doc.status} · Updated{" "}
                    {new Date(doc.updated_at).toLocaleString()}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <Link href={studioHref}>
                    <Button variant="outline" size="sm" className="h-7 gap-1 px-2 text-xs">
                      <ExternalLink className="h-3 w-3" />
                      Open
                    </Button>
                  </Link>
                  <Link href={workspaceHref}>
                    <Button variant="ghost" size="sm" className="h-7 px-2 text-xs">
                      Workspace
                    </Button>
                  </Link>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={isBusy}
                    onClick={() => {
                      setRenamingId(doc.draft_id);
                      setRenameText(doc.title);
                    }}
                    className="h-7 px-2 text-xs"
                    title="Rename"
                  >
                    <Pencil className="h-3 w-3" />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={isBusy}
                    onClick={() => handleDuplicate(doc)}
                    className="h-7 px-2 text-xs"
                    title="Duplicate draft"
                  >
                    <Copy className="h-3 w-3" />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={isBusy}
                    onClick={() => handleDelete(doc)}
                    className="h-7 px-2 text-xs text-muted-foreground hover:text-destructive"
                    title="Delete draft"
                  >
                    <Trash2 className="h-3 w-3" />
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
