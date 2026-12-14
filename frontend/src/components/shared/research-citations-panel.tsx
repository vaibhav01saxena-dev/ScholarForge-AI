"use client";

import * as React from "react";
import {
  Check,
  Loader2,
  Plus,
  Search,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  addCitation,
  type CitationRecord,
  deleteCitation,
  type DiscoveredPaper,
  listCitations,
  searchAcademicPapers,
  updateCitation,
  uploadCitationPdf,
  verifyDoi,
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

export function ResearchCitationsPanel({ projectId }: { projectId: string | null }) {
  const [query, setQuery] = React.useState("");
  const [yearFrom, setYearFrom] = React.useState("");
  const [source, setSource] = React.useState<"all" | "crossref" | "openalex">("all");
  const [doiInput, setDoiInput] = React.useState("");

  const [manualTitle, setManualTitle] = React.useState("");
  const [manualAuthors, setManualAuthors] = React.useState("");
  const [manualYear, setManualYear] = React.useState("");
  const [manualDoi, setManualDoi] = React.useState("");

  const [discovered, setDiscovered] = React.useState<DiscoveredPaper[]>([]);
  const [saved, setSaved] = React.useState<CitationRecord[]>([]);
  const [searching, setSearching] = React.useState(false);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const [statusMsg, setStatusMsg] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!projectId) return;
    let active = true;
    listCitations(projectId)
      .then((rows) => {
        if (active) setSaved(rows);
      })
      .catch((err) => {
        if (active) setErrorMsg(err instanceof Error ? err.message : "Failed to load saved citations.");
      });
    return () => {
      active = false;
    };
  }, [projectId]);

  if (!projectId) {
    return (
      <div className="rounded-md border border-dashed border-border bg-card/50 p-6 text-center text-xs text-muted-foreground">
        Create or select a saved research paper project in &quot;Project Brief &amp;
        References&quot; first to search and approve citations.
      </div>
    );
  }

  const handleSearch = async () => {
    setSearching(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const res = await searchAcademicPapers({
        q: query,
        yearFrom: yearFrom ? Number(yearFrom) : undefined,
        source,
      });
      setDiscovered(res);
      setStatusMsg(`Found ${res.length} bibliographic record(s) (metadata/abstracts only).`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  };

  const handleVerifyDoi = async () => {
    if (!doiInput.trim()) return;
    setSearching(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const paper = await verifyDoi(doiInput);
      setDiscovered((prev) => [paper, ...prev]);
      setStatusMsg(`Verified DOI ${paper.doi} via Crossref.`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "DOI verification failed.");
    } finally {
      setSearching(false);
    }
  };

  const handleSavePaper = async (paper: DiscoveredPaper, approved: boolean) => {
    setErrorMsg(null);
    try {
      const created = await addCitation({
        project_id: projectId,
        source: paper.source,
        title: paper.title,
        authors: paper.authors,
        year: paper.year,
        doi: paper.doi,
        venue: paper.venue,
        abstract: paper.abstract,
        approved,
        has_full_text: paper.has_full_text,
      });
      setSaved((prev) => [created, ...prev]);
      setStatusMsg(`Saved "${created.title}" (${approved ? "Approved" : "Pending review"}).`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save citation.");
    }
  };

  const handleAddManual = async () => {
    if (!manualTitle.trim()) return;
    setErrorMsg(null);
    try {
      const created = await addCitation({
        project_id: projectId,
        source: "manual",
        title: manualTitle,
        authors: manualAuthors
          .split(",")
          .map((a) => a.trim())
          .filter(Boolean),
        year: manualYear ? Number(manualYear) : null,
        doi: manualDoi,
        venue: "",
        abstract: "",
        approved: true,
        has_full_text: false,
      });
      setSaved((prev) => [created, ...prev]);
      setManualTitle("");
      setManualAuthors("");
      setManualYear("");
      setManualDoi("");
      setStatusMsg(`Added manual citation "${created.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to add citation.");
    }
  };

  const handleToggleApprove = async (cit: CitationRecord) => {
    try {
      const updated = await updateCitation(cit.id, { approved: !cit.approved });
      setSaved((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Update failed.");
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await deleteCitation(id);
      setSaved((prev) => prev.filter((c) => c.id !== id));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
    }
  };

  const handleAttachPdf = async (citId: string, file: File) => {
    setErrorMsg(null);
    try {
      const updated = await uploadCitationPdf(citId, file);
      setSaved((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      setStatusMsg(`Attached full-text PDF to "${updated.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "PDF upload failed.");
    }
  };

  return (
    <div className="space-y-5">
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

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Discovery & Manual Entry */}
        <div className="space-y-5 lg:col-span-6">
          <section className="space-y-3 rounded-md border border-border bg-card p-4">
            <h3 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
              Crossref &amp; OpenAlex Discovery
            </h3>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-12">
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Keywords (e.g., transformer citation retrieval)"
                className="sm:col-span-6"
              />
              <Input
                type="number"
                value={yearFrom}
                onChange={(e) => setYearFrom(e.target.value)}
                placeholder="Year >="
                className="sm:col-span-2"
              />
              <Select
                value={source}
                onValueChange={(v) =>
                  v && setSource(v as "all" | "crossref" | "openalex")
                }
              >
                <SelectTrigger className="sm:col-span-4">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">Both APIs</SelectItem>
                  <SelectItem value="openalex">OpenAlex</SelectItem>
                  <SelectItem value="crossref">Crossref</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                size="sm"
                disabled={searching || !query.trim()}
                onClick={handleSearch}
                className="gap-1.5"
              >
                {searching ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                Search Papers
              </Button>
              <Input
                value={doiInput}
                onChange={(e) => setDoiInput(e.target.value)}
                placeholder="Verify DOI (10.xxxx/...)"
                className="h-8 flex-1 text-xs"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={searching || !doiInput.trim()}
                onClick={handleVerifyDoi}
                className="gap-1"
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                Verify
              </Button>
            </div>

            <Separator />

            {discovered.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                Search results display verified bibliographic metadata and available
                abstracts (not full paper text).
              </p>
            ) : (
              <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                {discovered.map((paper, idx) => (
                  <div
                    key={`${paper.doi || paper.title}-${idx}`}
                    className="space-y-1.5 rounded-sm border border-border p-3 text-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <p className="font-medium text-foreground">{paper.title}</p>
                      <span className="shrink-0 font-mono text-[10px] uppercase text-muted-foreground">
                        {paper.source} · Metadata only
                      </span>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      {paper.authors.slice(0, 3).join(", ") || "Unknown"} ·{" "}
                      {paper.year ?? "n.d."} {paper.doi ? `· DOI: ${paper.doi}` : ""}
                    </p>
                    {paper.abstract ? (
                      <p className="line-clamp-2 text-[11px] text-muted-foreground">
                        {paper.abstract}
                      </p>
                    ) : null}
                    <div className="pt-1">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => handleSavePaper(paper, true)}
                        className="h-7 gap-1 px-2 text-xs"
                      >
                        <Plus className="h-3 w-3" />
                        Approve &amp; Add
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="space-y-3 rounded-md border border-border bg-card p-4">
            <h3 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
              Add Manual Reference
            </h3>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <Label htmlFor="man-title" className="text-xs">
                  Title
                </Label>
                <Input
                  id="man-title"
                  value={manualTitle}
                  onChange={(e) => setManualTitle(e.target.value)}
                  placeholder="Paper or book title"
                />
              </div>
              <div>
                <Label htmlFor="man-authors" className="text-xs">
                  Authors (comma-separated)
                </Label>
                <Input
                  id="man-authors"
                  value={manualAuthors}
                  onChange={(e) => setManualAuthors(e.target.value)}
                  placeholder="J. Doe, A. Smith"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <Label htmlFor="man-year" className="text-xs">
                    Year
                  </Label>
                  <Input
                    id="man-year"
                    type="number"
                    value={manualYear}
                    onChange={(e) => setManualYear(e.target.value)}
                    placeholder="2024"
                  />
                </div>
                <div>
                  <Label htmlFor="man-doi" className="text-xs">
                    DOI
                  </Label>
                  <Input
                    id="man-doi"
                    value={manualDoi}
                    onChange={(e) => setManualDoi(e.target.value)}
                    placeholder="10.xxxx/..."
                  />
                </div>
              </div>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!manualTitle.trim()}
              onClick={handleAddManual}
              className="gap-1.5"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Reference
            </Button>
          </section>
        </div>

        {/* Saved & Approved Citations */}
        <div className="lg:col-span-6">
          <section className="space-y-3 rounded-md border border-border bg-card p-4">
            <div className="flex items-center justify-between">
              <h3 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
                Project Citation Library
              </h3>
              <span className="font-mono text-[11px] text-muted-foreground">
                {saved.filter((c) => c.approved).length} approved / {saved.length} total
              </span>
            </div>
            <p className="text-xs text-muted-foreground">
              Only approved sources are incorporated into generated manuscript
              sections and the deterministic bibliography.
            </p>
            <Separator />

            {saved.length === 0 ? (
              <p className="py-8 text-center text-xs text-muted-foreground">
                No citations saved for this manuscript yet.
              </p>
            ) : (
              <div className="max-h-[460px] space-y-2 overflow-y-auto pr-1">
                {saved.map((cit) => (
                  <div
                    key={cit.id}
                    className="flex items-start justify-between gap-3 rounded-sm border border-border p-3 text-xs"
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={cit.approved}
                          onChange={() => handleToggleApprove(cit)}
                          className="h-3.5 w-3.5 accent-primary"
                          aria-label={`Approve ${cit.title}`}
                        />
                        <p className="truncate font-medium text-foreground">
                          {cit.title}
                        </p>
                      </div>
                      <p className="font-mono text-[11px] text-muted-foreground">
                        {cit.authors.slice(0, 3).join(", ") || "Unknown"} ({cit.year ?? "n.d."})
                        {cit.doi ? ` · ${cit.doi}` : ""} ·{" "}
                        {cit.has_full_text ? "Full text" : "Metadata only"}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <label className="cursor-pointer text-[11px] text-primary hover:underline">
                        {cit.has_full_text ? "PDF OK" : "Attach PDF"}
                        <input
                          type="file"
                          accept=".pdf,application/pdf"
                          className="hidden"
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            if (f) void handleAttachPdf(cit.id, f);
                            e.target.value = "";
                          }}
                        />
                      </label>
                      <button
                        type="button"
                        onClick={() => handleDelete(cit.id)}
                        className="shrink-0 text-muted-foreground hover:text-destructive"
                        aria-label={`Remove ${cit.title}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
