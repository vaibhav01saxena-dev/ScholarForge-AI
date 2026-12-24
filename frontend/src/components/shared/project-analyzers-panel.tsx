"use client";

import * as React from "react";
import {
  Camera,
  Check,
  GitBranch,
  Loader2,
  Save,
  Trash2,
  Upload,
} from "lucide-react";
import {
  analyzeGithubRepository,
  captureWebsiteScreenshots,
  deleteRepositoryAnalysis,
  deleteScreenshot,
  getScreenshotFilePath,
  listRepositoryAnalyses,
  listScreenshots,
  type RepoAnalysisRecord,
  type ScreenshotRecord,
  updateRepositoryAnalysis,
  updateScreenshot,
  uploadManualScreenshot,
  uploadRepositoryZip,
  type WorkspaceType,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { AuthenticatedImage } from "@/components/shared/authenticated-media";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { Textarea } from "@/components/ui/textarea";
import { platformInfo } from "@/lib/connection";

interface ProjectAnalyzersPanelProps {
  workspaceType: WorkspaceType;
  projectId: string | null;
}

export function ProjectAnalyzersPanel({
  workspaceType,
  projectId,
}: ProjectAnalyzersPanelProps) {
  // Website screenshot state
  const [siteUrl, setSiteUrl] = React.useState("");
  const [sitePaths, setSitePaths] = React.useState("");
  const [maxPages, setMaxPages] = React.useState(3);
  const [siteAuthorized, setSiteAuthorized] = React.useState(false);
  const [capturing, setCapturing] = React.useState(false);
  const [shotUploadPct, setShotUploadPct] = React.useState<number | null>(null);
  const [screenshots, setScreenshots] = React.useState<ScreenshotRecord[]>([]);
  const shotInputRef = React.useRef<HTMLInputElement>(null);

  // Repository analyzer state
  const [repoUrl, setRepoUrl] = React.useState("");
  const [repoAuthorized, setRepoAuthorized] = React.useState(false);
  const [analyzingRepo, setAnalyzingRepo] = React.useState(false);
  const [zipUploadPct, setZipUploadPct] = React.useState<number | null>(null);
  const [repos, setRepos] = React.useState<RepoAnalysisRecord[]>([]);
  const [editingRepoId, setEditingRepoId] = React.useState<string | null>(null);
  const [editArch, setEditArch] = React.useState("");
  const [editFeatures, setEditFeatures] = React.useState("");
  const zipInputRef = React.useRef<HTMLInputElement>(null);

  const [statusMsg, setStatusMsg] = React.useState<string | null>(null);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const [loadFailed, setLoadFailed] = React.useState(false);
  const [reloadTick, setReloadTick] = React.useState(0);
  const captureDisabled = platformInfo()?.website_capture_enabled === false;

  React.useEffect(() => {
    if (!projectId) {
      return;
    }
    let active = true;
    Promise.all([
      listScreenshots({ workspaceType, projectId }),
      listRepositoryAnalyses(workspaceType, projectId),
    ])
      .then(([shotList, repoList]) => {
        if (!active) return;
        setScreenshots(shotList);
        setRepos(repoList);
        setLoadFailed(false);
      })
      .catch((err) => {
        if (!active) return;
        setLoadFailed(true);
        setErrorMsg(
          err instanceof Error ? err.message : "Failed to load project evidence."
        );
      });

    return () => {
      active = false;
    };
  }, [workspaceType, projectId, reloadTick]);

  if (!projectId) {
    return (
      <div className="rounded-md border border-dashed border-border bg-card/50 p-6 text-center text-xs text-muted-foreground">
        Create or select a saved project in the &quot;Project Brief &amp;
        References&quot; tab first to attach website screenshots and repository
        analyses.
      </div>
    );
  }

  const handleCaptureSite = async () => {
    setCapturing(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const paths = sitePaths
        .split(",")
        .map((p) => p.trim())
        .filter(Boolean);
      const captured = await captureWebsiteScreenshots({
        url: siteUrl,
        paths,
        max_pages: maxPages,
        workspace_type: workspaceType,
        project_id: projectId,
        authorized: siteAuthorized,
      });
      setScreenshots((prev) => [...captured, ...prev]);
      setStatusMsg(`Captured ${captured.length} page screenshot(s).`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Website capture failed.");
    } finally {
      setCapturing(false);
    }
  };

  const handleManualShot = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorMsg(null);
    setStatusMsg(null);
    setShotUploadPct(0);
    try {
      const uploaded = await uploadManualScreenshot(
        file,
        { workspaceType, projectId },
        (pct) => setShotUploadPct(pct)
      );
      setScreenshots((prev) => [uploaded, ...prev]);
      setStatusMsg(`Uploaded screenshot "${uploaded.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setShotUploadPct(null);
      e.target.value = "";
    }
  };

  const handleToggleShot = async (shot: ScreenshotRecord) => {
    try {
      const updated = await updateScreenshot(shot.id, { selected: !shot.selected });
      setScreenshots((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Update failed.");
    }
  };

  const handleDeleteShot = async (shotId: string) => {
    try {
      await deleteScreenshot(shotId);
      setScreenshots((prev) => prev.filter((s) => s.id !== shotId));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
    }
  };

  const handleAnalyzeGithub = async () => {
    setAnalyzingRepo(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const analysis = await analyzeGithubRepository({
        repo_url: repoUrl,
        workspace_type: workspaceType,
        project_id: projectId,
        authorized: repoAuthorized,
      });
      setRepos((prev) => [analysis, ...prev]);
      setStatusMsg(`Analyzed repository "${analysis.source_label}".`);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "GitHub analysis failed."
      );
    } finally {
      setAnalyzingRepo(false);
    }
  };

  const handleUploadZip = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorMsg(null);
    setStatusMsg(null);
    setZipUploadPct(0);
    try {
      const analysis = await uploadRepositoryZip(
        file,
        workspaceType,
        projectId,
        repoAuthorized,
        (pct) => setZipUploadPct(pct)
      );
      setRepos((prev) => [analysis, ...prev]);
      setStatusMsg(`Analyzed ZIP "${analysis.source_label}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "ZIP analysis failed.");
    } finally {
      setZipUploadPct(null);
      e.target.value = "";
    }
  };

  const startEditRepo = (repo: RepoAnalysisRecord) => {
    setEditingRepoId(repo.id);
    setEditArch(repo.architecture_summary);
    setEditFeatures(repo.implemented_features.join("\n"));
  };

  const saveEditRepo = async (repoId: string) => {
    try {
      const updated = await updateRepositoryAnalysis(repoId, {
        architecture_summary: editArch,
        implemented_features: editFeatures
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setRepos((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      setEditingRepoId(null);
      setStatusMsg("Repository analysis updated.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save edits.");
    }
  };

  const handleDeleteRepo = async (repoId: string) => {
    try {
      await deleteRepositoryAnalysis(repoId);
      setRepos((prev) => prev.filter((r) => r.id !== repoId));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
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

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Website Screenshot Agent */}
        <section className="space-y-4 rounded-md border border-border bg-card p-5">
          <div className="flex items-center justify-between">
            <h3 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
              Website Screenshot Agent
            </h3>
            <span className="font-mono text-[11px] text-muted-foreground">
              {screenshots.length} captured
            </span>
          </div>

          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor={`${workspaceType}-site-url`} className="text-xs">
                Target Website URL (Public HTTPS/HTTP)
              </Label>
              <Input
                id={`${workspaceType}-site-url`}
                value={siteUrl}
                onChange={(e) => setSiteUrl(e.target.value)}
                placeholder="https://example.com"
              />
            </div>

            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-2 space-y-1.5">
                <Label htmlFor={`${workspaceType}-site-paths`} className="text-xs">
                  Optional Paths (comma-separated)
                </Label>
                <Input
                  id={`${workspaceType}-site-paths`}
                  value={sitePaths}
                  onChange={(e) => setSitePaths(e.target.value)}
                  placeholder="/about, /docs"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor={`${workspaceType}-max-pages`} className="text-xs">
                  Max Pages
                </Label>
                <Input
                  id={`${workspaceType}-max-pages`}
                  type="number"
                  min={1}
                  max={8}
                  value={maxPages}
                  onChange={(e) =>
                    setMaxPages(Math.min(8, Math.max(1, Number(e.target.value) || 1)))
                  }
                />
              </div>
            </div>

            <label className="flex cursor-pointer items-start gap-2 text-xs text-muted-foreground">
              <input
                type="checkbox"
                checked={siteAuthorized}
                onChange={(e) => setSiteAuthorized(e.target.checked)}
                className="mt-0.5 h-3.5 w-3.5 accent-primary"
              />
              <span>
                I confirm I am authorized to inspect and capture screenshots from
                this website (read-only navigation).
              </span>
            </label>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                size="sm"
                disabled={captureDisabled || capturing || !siteUrl.trim()}
                title={captureDisabled ? "Automated website capture is disabled on this server profile" : undefined}
                onClick={handleCaptureSite}
                className="gap-1.5"
              >
                {capturing ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Camera className="h-3.5 w-3.5" />
                )}
                {capturing ? "Capturing..." : "Capture Pages"}
              </Button>

              <input
                ref={shotInputRef}
                type="file"
                accept=".png,.jpg,.jpeg,.webp"
                onChange={handleManualShot}
                className="hidden"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={shotUploadPct !== null}
                onClick={() => shotInputRef.current?.click()}
                className="gap-1.5"
              >
                <Upload className="h-3.5 w-3.5" />
                {shotUploadPct !== null
                  ? `Uploading ${shotUploadPct}%`
                  : "Manual Upload"}
              </Button>
            </div>
          </div>

          {captureDisabled ? (
            <p className="text-xs text-muted-foreground">
              Automated website capture is disabled on this server profile. Use <strong>Manual Upload</strong> to attach screenshots.
            </p>
          ) : null}

          <Separator />

          {loadFailed ? (
            <div role="alert" className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
              <span>Unable to load screenshots.</span>
              <Button type="button" variant="outline" size="sm" onClick={() => { setLoadFailed(false); setReloadTick((n) => n + 1); }}>
                Retry
              </Button>
            </div>
          ) : screenshots.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              No screenshots linked to this project yet.
            </p>
          ) : (
            <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
              {screenshots.map((shot) => (
                <div
                  key={shot.id}
                  className="flex items-start justify-between gap-3 rounded-sm border border-border p-2.5 text-xs"
                >
                  <div className="flex min-w-0 items-start gap-2.5">
                    <input
                      type="checkbox"
                      checked={shot.selected}
                      onChange={() => handleToggleShot(shot)}
                      className="mt-1 h-3.5 w-3.5 accent-primary"
                      aria-label={`Include ${shot.title}`}
                    />
                    <AuthenticatedImage
                      path={getScreenshotFilePath(shot.id)}
                      alt={shot.title}
                      className="h-12 w-16 shrink-0 rounded-sm border border-border object-cover"
                    />
                    <div className="min-w-0">
                      <p className="truncate font-medium text-foreground">
                        {shot.title}
                      </p>
                      <p className="line-clamp-2 text-[11px] text-muted-foreground">
                        {shot.description || shot.page_path || "Uploaded image"}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleDeleteShot(shot.id)}
                    className="shrink-0 text-muted-foreground hover:text-destructive"
                    aria-label={`Delete ${shot.title}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* GitHub Repository Analyzer */}
        <section className="space-y-4 rounded-md border border-border bg-card p-5">
          <div className="flex items-center justify-between">
            <h3 className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted-foreground">
              GitHub &amp; Source Code Analyzer
            </h3>
            <span className="font-mono text-[11px] text-muted-foreground">
              {repos.length} analyzed
            </span>
          </div>

          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor={`${workspaceType}-repo-url`} className="text-xs">
                Public GitHub Repository URL
              </Label>
              <Input
                id={`${workspaceType}-repo-url`}
                value={repoUrl}
                onChange={(e) => setRepoUrl(e.target.value)}
                placeholder="https://github.com/owner/repository"
              />
            </div>

            <label className="flex cursor-pointer items-start gap-2 text-xs text-muted-foreground">
              <input
                type="checkbox"
                checked={repoAuthorized}
                onChange={(e) => setRepoAuthorized(e.target.checked)}
                className="mt-0.5 h-3.5 w-3.5 accent-primary"
              />
              <span>
                I confirm I am authorized to analyze this repository or source-code
                archive.
              </span>
            </label>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                size="sm"
                disabled={analyzingRepo || !repoUrl.trim()}
                onClick={handleAnalyzeGithub}
                className="gap-1.5"
              >
                {analyzingRepo ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <GitBranch className="h-3.5 w-3.5" />
                )}
                {analyzingRepo ? "Analyzing Repo..." : "Analyze GitHub URL"}
              </Button>

              <input
                ref={zipInputRef}
                type="file"
                accept=".zip"
                onChange={handleUploadZip}
                className="hidden"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={zipUploadPct !== null}
                onClick={() => zipInputRef.current?.click()}
                className="gap-1.5"
              >
                <Upload className="h-3.5 w-3.5" />
                {zipUploadPct !== null ? `Uploading ${zipUploadPct}%` : "Upload ZIP"}
              </Button>
            </div>
          </div>

          <Separator />

          {repos.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              No repository analyses stored for this project yet.
            </p>
          ) : (
            <div className="max-h-72 space-y-3 overflow-y-auto pr-1">
              {repos.map((repo) => {
                const isEditing = editingRepoId === repo.id;
                return (
                  <div
                    key={repo.id}
                    className="space-y-2 rounded-sm border border-border p-3 text-xs"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-foreground">
                        {repo.source_label}
                      </span>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-[11px] text-muted-foreground">
                          {repo.files_scanned} scanned / {repo.files_skipped} skipped
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            isEditing ? setEditingRepoId(null) : startEditRepo(repo)
                          }
                          className="text-primary hover:underline"
                        >
                          {isEditing ? "Cancel" : "Edit"}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteRepo(repo.id)}
                          className="text-muted-foreground hover:text-destructive"
                          aria-label={`Delete ${repo.source_label}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    {isEditing ? (
                      <div className="space-y-2 pt-1">
                        <Textarea
                          rows={2}
                          value={editArch}
                          onChange={(e) => setEditArch(e.target.value)}
                          placeholder="Architecture summary"
                          className="text-xs"
                        />
                        <Textarea
                          rows={3}
                          value={editFeatures}
                          onChange={(e) => setEditFeatures(e.target.value)}
                          placeholder="One implemented feature per line"
                          className="text-xs"
                        />
                        <Button
                          type="button"
                          size="sm"
                          onClick={() => saveEditRepo(repo.id)}
                          className="gap-1.5"
                        >
                          <Save className="h-3.5 w-3.5" />
                          Save Corrections
                        </Button>
                      </div>
                    ) : (
                      <>
                        <p className="text-muted-foreground">
                          {repo.architecture_summary}
                        </p>
                        {repo.dependencies.length > 0 ? (
                          <p className="font-mono text-[11px] text-muted-foreground">
                            Deps: {repo.dependencies.slice(0, 8).join(", ")}
                          </p>
                        ) : null}
                        {repo.api_endpoints.length > 0 ? (
                          <p className="font-mono text-[11px] text-muted-foreground">
                            Endpoints: {repo.api_endpoints.slice(0, 4).join(" | ")}
                          </p>
                        ) : null}
                      </>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
