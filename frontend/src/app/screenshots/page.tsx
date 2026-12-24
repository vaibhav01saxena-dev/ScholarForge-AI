"use client";

import * as React from "react";
import {
  Camera,
  Check,
  Image as ImageIcon,
  Loader2,
  Save,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import { EmptyState } from "@/components/shared/empty-state";
import { AuthenticatedImage } from "@/components/shared/authenticated-media";
import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import {
  captureWebsiteScreenshots,
  deleteScreenshot,
  getScreenshotFilePath,
  listScreenshots,
  type ScreenshotRecord,
  updateScreenshot,
  uploadManualScreenshot,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import { platformInfo } from "@/lib/connection";

export default function ScreenshotsPage() {
  const [screenshots, setScreenshots] = React.useState<ScreenshotRecord[]>([]);
  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [editTitle, setEditTitle] = React.useState("");
  const [editDescription, setEditDescription] = React.useState("");
  const [sourceFilter, setSourceFilter] = React.useState<
    "all" | "captured" | "uploaded"
  >("all");
  const [search, setSearch] = React.useState("");

  const [captureUrl, setCaptureUrl] = React.useState("");
  const [capturePaths, setCapturePaths] = React.useState("");
  const [authorized, setAuthorized] = React.useState(false);
  const [capturing, setCapturing] = React.useState(false);
  const [uploadProgress, setUploadProgress] = React.useState<number | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [loading, setLoading] = React.useState(true);
  const [loadFailed, setLoadFailed] = React.useState(false);
  const [reloadTick, setReloadTick] = React.useState(0);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const [statusMsg, setStatusMsg] = React.useState<string | null>(null);
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const captureDisabled = platformInfo()?.website_capture_enabled === false;

  const selectShot = React.useCallback((shot: ScreenshotRecord | null) => {
    if (shot) {
      setSelectedId(shot.id);
      setEditTitle(shot.title);
      setEditDescription(shot.description);
    } else {
      setSelectedId(null);
      setEditTitle("");
      setEditDescription("");
    }
  }, []);

  React.useEffect(() => {
    let active = true;
    listScreenshots()
      .then((data) => {
        if (!active) return;
        setScreenshots(data);
        setErrorMsg(null);
        if (data.length > 0) selectShot(data[0]);
      })
      .catch((err) => {
        if (!active) return;
        setLoadFailed(true);
        setErrorMsg(
          err instanceof Error
            ? err.message
            : "Unable to load screenshots."
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectShot, reloadTick]);

  const filteredShots = React.useMemo(() => {
    return screenshots.filter((s) => {
      if (sourceFilter !== "all" && s.source_type !== sourceFilter) return false;
      const q = search.trim().toLowerCase();
      if (!q) return true;
      return (
        s.title.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q) ||
        s.page_url.toLowerCase().includes(q)
      );
    });
  }, [screenshots, sourceFilter, search]);

  const selectedShot = React.useMemo(
    () => screenshots.find((s) => s.id === selectedId) ?? null,
    [screenshots, selectedId]
  );

  const handleCapture = async () => {
    setCapturing(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const paths = capturePaths
        .split(",")
        .map((p) => p.trim())
        .filter(Boolean);
      const created = await captureWebsiteScreenshots({
        url: captureUrl,
        paths,
        max_pages: 3,
        workspace_type: "shared",
        authorized,
      });
      setScreenshots((prev) => [...created, ...prev]);
      if (created[0]) selectShot(created[0]);
      setStatusMsg(`Captured ${created.length} page screenshot(s).`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Website capture failed.");
    } finally {
      setCapturing(false);
    }
  };

  const handleManualUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorMsg(null);
    setStatusMsg(null);
    setUploadProgress(0);
    try {
      const uploaded = await uploadManualScreenshot(
        file,
        { workspaceType: "shared" },
        (pct) => setUploadProgress(pct)
      );
      setScreenshots((prev) => [uploaded, ...prev]);
      selectShot(uploaded);
      setStatusMsg(`Uploaded "${uploaded.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploadProgress(null);
      e.target.value = "";
    }
  };

  const handleSaveEdit = async () => {
    if (!selectedShot) return;
    setSaving(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const updated = await updateScreenshot(selectedShot.id, {
        title: editTitle,
        description: editDescription,
      });
      setScreenshots((prev) =>
        prev.map((s) => (s.id === updated.id ? updated : s))
      );
      setStatusMsg("Screenshot metadata updated.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Update failed.");
    } finally {
      setSaving(false);
    }
  };

  const handleToggleSelect = async (shot: ScreenshotRecord) => {
    try {
      const updated = await updateScreenshot(shot.id, { selected: !shot.selected });
      setScreenshots((prev) =>
        prev.map((s) => (s.id === updated.id ? updated : s))
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to toggle selection.");
    }
  };

  const handleDelete = async (shotId: string) => {
    setErrorMsg(null);
    try {
      await deleteScreenshot(shotId);
      const remaining = screenshots.filter((s) => s.id !== shotId);
      setScreenshots(remaining);
      if (selectedId === shotId) {
        selectShot(remaining[0] ?? null);
      }
      setStatusMsg("Screenshot deleted.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Library · Screenshot Agent"
        title="Screenshot Library"
        description="Capture same-origin web pages via headless Chromium or upload manual screenshots for project reports and papers."
        actions={
          <>
            <input
              ref={fileInputRef}
              type="file"
              accept=".png,.jpg,.jpeg,.webp"
              onChange={handleManualUpload}
              className="hidden"
            />
            <Button
              size="sm"
              disabled={uploadProgress !== null}
              onClick={() => fileInputRef.current?.click()}
              className="gap-1.5"
            >
              <Upload className="h-3.5 w-3.5" />
              {uploadProgress !== null
                ? `Uploading ${uploadProgress}%`
                : "Upload Figure"}
            </Button>
          </>
        }
      />

      {/* Quick URL Capture Bar */}
      <section className="space-y-3 rounded-md border border-border bg-card p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
          <div className="space-y-1 sm:col-span-5">
            <Label htmlFor="lib-capture-url" className="text-xs">
              Website URL
            </Label>
            <Input
              id="lib-capture-url"
              value={captureUrl}
              disabled={captureDisabled}
              onChange={(e) => setCaptureUrl(e.target.value)}
              placeholder="https://example.com"
            />
          </div>
          <div className="space-y-1 sm:col-span-5">
            <Label htmlFor="lib-capture-paths" className="text-xs">
              Optional Paths (comma-separated)
            </Label>
            <Input
              id="lib-capture-paths"
              value={capturePaths}
              disabled={captureDisabled}
              onChange={(e) => setCapturePaths(e.target.value)}
              placeholder="/docs, /pricing"
            />
          </div>
          <div className="flex items-end sm:col-span-2">
            <Button
              type="button"
              size="sm"
              disabled={captureDisabled || capturing || !captureUrl.trim()}
              title={captureDisabled ? "Automated website capture is disabled on this server profile" : undefined}
              onClick={handleCapture}
              className="w-full gap-1.5"
            >
              {capturing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Camera className="h-3.5 w-3.5" />
              )}
              {capturing ? "Capturing..." : "Capture"}
            </Button>
          </div>
        </div>

        {captureDisabled ? (
          <p className="text-xs text-muted-foreground">
            Automated website capture is disabled on this server profile for security and memory limits. Use <strong>Upload Figure</strong> above to attach screenshots manually.
          </p>
        ) : (
        <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
          <input
            type="checkbox"
            checked={authorized}
            onChange={(e) => setAuthorized(e.target.checked)}
            className="h-3.5 w-3.5 accent-primary"
          />
          <span>
            I confirm I am authorized to capture read-only screenshots from this
            website.
          </span>
        </label>
        )}
      </section>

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
          value={sourceFilter}
          onValueChange={(val) => {
            if (val === "all" || val === "captured" || val === "uploaded") {
              setSourceFilter(val);
            }
          }}
        >
          <TabsList>
            <TabsTrigger value="all">All Assets</TabsTrigger>
            <TabsTrigger value="captured">Browser Captures</TabsTrigger>
            <TabsTrigger value="uploaded">Uploaded Figures</TabsTrigger>
          </TabsList>
        </Tabs>

        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by title or URL..."
            className="pl-8"
            aria-label="Filter screenshots"
          />
        </div>
      </div>

      {loading ? (
        <div className="flex items-center justify-center rounded-md border border-border bg-card py-12 text-xs text-muted-foreground">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          Loading screenshots...
        </div>
      ) : loadFailed ? (
        <div role="alert" className="flex flex-col items-center justify-center gap-3 rounded-md border border-border bg-card py-12 text-xs text-muted-foreground">
          <span>{errorMsg || "Unable to load screenshots."}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => { setLoading(true); setLoadFailed(false); setReloadTick((n) => n + 1); }}>
            Retry
          </Button>
        </div>
      ) : filteredShots.length === 0 ? (
        <EmptyState
          icon={ImageIcon}
          title="No screenshots or figures yet"
          description="Capture a public website above or upload a PNG/JPEG/WEBP screenshot manually."
          note="Read-only Chromium capture with SSRF protection and origin isolation"
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-2 lg:col-span-5">
            {filteredShots.map((shot) => {
              const isSelected = shot.id === selectedShot?.id;
              return (
                <div
                  key={shot.id}
                  onClick={() => selectShot(shot)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") selectShot(shot);
                  }}
                  className={cn(
                    "flex cursor-pointer items-start justify-between gap-3 rounded-md border p-3 transition-colors",
                    isSelected
                      ? "border-primary bg-card"
                      : "border-border bg-card/60 hover:border-foreground/25"
                  )}
                >
                  <div className="flex min-w-0 items-start gap-2.5">
                    <input
                      type="checkbox"
                      checked={shot.selected}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => handleToggleSelect(shot)}
                      className="mt-1 h-3.5 w-3.5 accent-primary"
                      aria-label={`Select ${shot.title}`}
                    />
                    <AuthenticatedImage
                      path={getScreenshotFilePath(shot.id)}
                      alt={shot.title}
                      className="h-12 w-16 shrink-0 rounded-sm border border-border object-cover"
                    />
                    <div className="min-w-0">
                      <p className="truncate text-xs font-medium text-foreground">
                        {shot.title}
                      </p>
                      <p className="truncate font-mono text-[11px] text-muted-foreground">
                        {shot.source_type === "captured"
                          ? shot.page_path || "/"
                          : "Manual upload"}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      void handleDelete(shot.id);
                    }}
                    className="shrink-0 text-muted-foreground hover:text-destructive"
                    aria-label={`Delete ${shot.title}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              );
            })}
          </div>

          {selectedShot ? (
            <div className="space-y-4 rounded-md border border-border bg-card p-5 lg:col-span-7">
              <div className="overflow-hidden rounded-sm border border-border bg-muted/20">
                <AuthenticatedImage
                  path={getScreenshotFilePath(selectedShot.id)}
                  alt={selectedShot.title}
                  className="max-h-80 w-full object-contain"
                />
              </div>

              <div className="space-y-3">
                <div className="space-y-1.5">
                  <Label htmlFor="shot-edit-title" className="text-xs">
                    Figure Title
                  </Label>
                  <Input
                    id="shot-edit-title"
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="shot-edit-desc" className="text-xs">
                    Caption / Description
                  </Label>
                  <Textarea
                    id="shot-edit-desc"
                    rows={3}
                    value={editDescription}
                    onChange={(e) => setEditDescription(e.target.value)}
                  />
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {(selectedShot.file_size / 1024).toFixed(0)} KB ·{" "}
                    {selectedShot.ui_features.slice(0, 3).join(", ") || "Image"}
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    disabled={saving}
                    onClick={handleSaveEdit}
                    className="gap-1.5"
                  >
                    {saving ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Save className="h-3.5 w-3.5" />
                    )}
                    Save Metadata
                  </Button>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
