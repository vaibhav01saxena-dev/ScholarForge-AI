import { AuthError, checkAccess, requireAccess, type DemoCredentials } from "@/lib/auth-session";

export type WorkspaceType = "project_report" | "research_paper";
export type WorkspaceScope = "shared" | WorkspaceType;

export interface DetectedSection {
  id: string;
  level: number;
  number: string;
  title: string;
  page: number;
}

export interface PageDimensions {
  width_pt: number;
  height_pt: number;
  width_mm: number;
  height_mm: number;
  paper_size: string;
}

export interface MarginsPt {
  top: number | null;
  bottom: number | null;
  left: number | null;
  right: number | null;
}

export interface TypographyProfile {
  body_font_size_pt: number | null;
  heading_font_sizes_pt: number[];
  font_families: string[];
}

export interface CitationProfile {
  detected_style: string;
  patterns_found: string[];
  sample_count: number;
}

export interface TemplateProfile {
  document_class: string;
  page_count: number;
  page_dimensions: PageDimensions | null;
  margins_pt: MarginsPt;
  typography: TypographyProfile;
  citation_profile: CitationProfile;
  table_count: number;
  detected_sections: DetectedSection[];
  is_scanned: boolean;
  extraction_limitations: string[];
  guidance_note: string;
}

export interface PagePreview {
  page: number;
  char_count: number;
  excerpt: string;
}

export interface ReferenceDocument {
  id: string;
  workspace_scope: WorkspaceScope;
  original_filename: string;
  file_size: number;
  page_count: number;
  is_scanned: boolean;
  extraction_status: string;
  template_profile: TemplateProfile;
  page_previews: PagePreview[];
  created_at: string;
  updated_at: string;
}

export interface SupportingDoc {
  id: string;
  project_id: string;
  original_filename: string;
  file_size: number;
  mime_type: string;
  notes: string;
  created_at: string;
}

export interface ProjectRecord {
  id: string;
  workspace_type: WorkspaceType;
  title: string;
  description: string;
  objectives: string;
  problem_statement: string;
  tech_stack: string;
  implemented_features: string;
  student_name: string;
  student_id: string;
  university: string;
  department: string;
  supervisor_name: string;
  custom_instructions: string;
  venue_format: string;
  citation_style: string;
  report_template: string;
  reference_ids: string[];
  supporting_docs: SupportingDoc[];
  created_at: string;
  updated_at: string;
}

export type ProjectPayload = Omit<
  ProjectRecord,
  "id" | "supporting_docs" | "created_at" | "updated_at"
>;

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8002";

const MAX_PDF_BYTES = 20 * 1024 * 1024;
const MAX_SUPPORTING_BYTES = 10 * 1024 * 1024;

async function protectedFetch(path: string, init?: RequestInit) {
  const access = requireAccess();
  const { token } = access;
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    cache: "no-store",
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
  });
  checkAccess(access, res.status);
  return res;
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const access = requireAccess();
  const res = await protectedFetch(path, init);
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") {
        detail = data.detail;
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(detail);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  const data: T = await res.json();
  checkAccess(access, res.status);
  return data;
}

function uploadWithProgress<T>(
  path: string,
  formData: FormData,
  onProgress?: (percent: number) => void
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE_URL}${path}`);
    const access = requireAccess();
    const { token } = access;
    if (token) {
      xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    }

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };

    xhr.onload = () => {
      try {
        checkAccess(access, xhr.status);
      } catch (error) {
        reject(error);
        return;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as T);
        } catch {
          reject(new Error("Invalid JSON response from server."));
        }
      } else {
        let detail = `Upload failed (${xhr.status})`;
        try {
          const parsed = JSON.parse(xhr.responseText);
          if (typeof parsed?.detail === "string") detail = parsed.detail;
        } catch {
          // ignore
        }
        reject(new Error(detail));
      }
    };

    xhr.onerror = () => {
      reject(new Error("Network error: unable to reach FastAPI backend."));
    };

    xhr.send(formData);
  });
}

export async function checkBackendHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE_URL}/health`);
    return res.ok;
  } catch {
    return false;
  }
}

export function listReferences(scope?: WorkspaceScope): Promise<ReferenceDocument[]> {
  const query = scope ? `?scope=${encodeURIComponent(scope)}` : "";
  return apiRequest<ReferenceDocument[]>(`/api/v1/references${query}`);
}

export function uploadReferencePdf(
  file: File,
  workspaceScope: WorkspaceScope = "shared",
  onProgress?: (percent: number) => void
): Promise<ReferenceDocument> {
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    return Promise.reject(new Error("Only .pdf files are supported."));
  }
  if (file.size === 0) {
    return Promise.reject(new Error("Selected PDF file is empty."));
  }
  if (file.size > MAX_PDF_BYTES) {
    return Promise.reject(new Error("PDF exceeds the 20 MB size limit."));
  }

  const formData = new FormData();
  formData.append("file", file);
  formData.append("workspace_scope", workspaceScope);
  return uploadWithProgress<ReferenceDocument>(
    "/api/v1/references/upload",
    formData,
    onProgress
  );
}

export function updateReferenceStructure(
  refId: string,
  payload: { document_class?: string; detected_sections: DetectedSection[] }
): Promise<ReferenceDocument> {
  return apiRequest<ReferenceDocument>(`/api/v1/references/${refId}/structure`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteReference(refId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/references/${refId}`, { method: "DELETE" });
}

export async function fetchAuthenticatedBlobUrl(path: string): Promise<string> {
  const access = requireAccess();
  const res = await protectedFetch(path);
  if (!res.ok) {
    throw new Error(`Request failed (${res.status})`);
  }
  const blob = await res.blob();
  checkAccess(access, res.status);
  return URL.createObjectURL(blob);
}

export async function downloadAuthenticatedFile(
  path: string,
  fallbackFilename: string
): Promise<void> {
  const access = requireAccess();
  const res = await protectedFetch(path);
  if (!res.ok) {
    let detail = `Download failed (${res.status})`;
    try {
      const parsed = await res.json();
      if (typeof parsed?.detail === "string") detail = parsed.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  const disp = res.headers.get("content-disposition") || "";
  const match = disp.match(/filename="?([^"]+)"?/i);
  const filename = match?.[1] || fallbackFilename;
  const blob = await res.blob();
  checkAccess(access, res.status);
  const url = URL.createObjectURL(blob);
  try {
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export function getReferenceFilePath(refId: string): string {
  return `/api/v1/references/${refId}/file`;
}

export function listProjects(workspaceType: WorkspaceType): Promise<ProjectRecord[]> {
  return apiRequest<ProjectRecord[]>(
    `/api/v1/projects?workspace_type=${encodeURIComponent(workspaceType)}`
  );
}

export function createProject(payload: ProjectPayload): Promise<ProjectRecord> {
  return apiRequest<ProjectRecord>("/api/v1/projects", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateProject(
  projectId: string,
  payload: Partial<ProjectPayload>
): Promise<ProjectRecord> {
  return apiRequest<ProjectRecord>(`/api/v1/projects/${projectId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteProject(projectId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/projects/${projectId}`, { method: "DELETE" });
}

export function uploadSupportingDoc(
  projectId: string,
  file: File,
  notes: string = "",
  onProgress?: (percent: number) => void
): Promise<SupportingDoc> {
  if (file.size === 0) {
    return Promise.reject(new Error("Selected file is empty."));
  }
  if (file.size > MAX_SUPPORTING_BYTES) {
    return Promise.reject(new Error("Supporting file exceeds the 10 MB size limit."));
  }

  const formData = new FormData();
  formData.append("file", file);
  formData.append("notes", notes);
  return uploadWithProgress<SupportingDoc>(
    `/api/v1/projects/${projectId}/supporting-docs`,
    formData,
    onProgress
  );
}

export function deleteSupportingDoc(projectId: string, docId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/projects/${projectId}/supporting-docs/${docId}`, {
    method: "DELETE",
  });
}

export interface ScreenshotRecord {
  id: string;
  workspace_type: WorkspaceScope;
  project_id: string | null;
  source_type: "captured" | "uploaded";
  page_url: string;
  page_path: string;
  title: string;
  description: string;
  headings: string[];
  ui_features: string[];
  content_excerpt: string;
  file_size: number;
  mime_type: string;
  selected: boolean;
  created_at: string;
  updated_at: string;
}

export interface RepoAnalysisRecord {
  id: string;
  workspace_type: WorkspaceType;
  project_id: string;
  source_type: "github_url" | "zip_upload";
  source_label: string;
  readme_summary: string;
  directory_tree: string[];
  dependencies: string[];
  architecture_summary: string;
  api_endpoints: string[];
  database_models: string[];
  implemented_features: string[];
  files_scanned: number;
  files_skipped: number;
  created_at: string;
  updated_at: string;
}

const MAX_SCREENSHOT_BYTES = 10 * 1024 * 1024;
const MAX_REPO_ZIP_BYTES = 30 * 1024 * 1024;

export function listScreenshots(params?: {
  workspaceType?: WorkspaceScope;
  projectId?: string;
  sourceType?: "captured" | "uploaded";
}): Promise<ScreenshotRecord[]> {
  const qs = new URLSearchParams();
  if (params?.workspaceType) qs.set("workspace_type", params.workspaceType);
  if (params?.projectId) qs.set("project_id", params.projectId);
  if (params?.sourceType) qs.set("source_type", params.sourceType);
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<ScreenshotRecord[]>(`/api/v1/screenshots${query}`);
}

export function captureWebsiteScreenshots(payload: {
  url: string;
  paths: string[];
  max_pages: number;
  workspace_type: WorkspaceScope;
  project_id?: string | null;
  authorized: boolean;
}): Promise<ScreenshotRecord[]> {
  return apiRequest<ScreenshotRecord[]>("/api/v1/screenshots/capture", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function uploadManualScreenshot(
  file: File,
  options: {
    title?: string;
    description?: string;
    workspaceType?: WorkspaceScope;
    projectId?: string | null;
  },
  onProgress?: (percent: number) => void
): Promise<ScreenshotRecord> {
  if (file.size === 0) {
    return Promise.reject(new Error("Selected image file is empty."));
  }
  if (file.size > MAX_SCREENSHOT_BYTES) {
    return Promise.reject(new Error("Screenshot exceeds the 10 MB size limit."));
  }
  const formData = new FormData();
  formData.append("file", file);
  formData.append("title", options.title ?? "");
  formData.append("description", options.description ?? "");
  formData.append("workspace_type", options.workspaceType ?? "shared");
  if (options.projectId) formData.append("project_id", options.projectId);

  return uploadWithProgress<ScreenshotRecord>(
    "/api/v1/screenshots/upload",
    formData,
    onProgress
  );
}

export function updateScreenshot(
  shotId: string,
  payload: { title?: string; description?: string; selected?: boolean }
): Promise<ScreenshotRecord> {
  return apiRequest<ScreenshotRecord>(`/api/v1/screenshots/${shotId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteScreenshot(shotId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/screenshots/${shotId}`, { method: "DELETE" });
}

export function getScreenshotFilePath(shotId: string): string {
  return `/api/v1/screenshots/${shotId}/file`;
}

export function listRepositoryAnalyses(
  workspaceType: WorkspaceType,
  projectId: string
): Promise<RepoAnalysisRecord[]> {
  const qs = new URLSearchParams({
    workspace_type: workspaceType,
    project_id: projectId,
  });
  return apiRequest<RepoAnalysisRecord[]>(`/api/v1/repositories?${qs.toString()}`);
}

export function analyzeGithubRepository(payload: {
  repo_url: string;
  workspace_type: WorkspaceType;
  project_id: string;
  authorized: boolean;
}): Promise<RepoAnalysisRecord> {
  return apiRequest<RepoAnalysisRecord>("/api/v1/repositories/analyze-url", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function uploadRepositoryZip(
  file: File,
  workspaceType: WorkspaceType,
  projectId: string,
  authorized: boolean,
  onProgress?: (percent: number) => void
): Promise<RepoAnalysisRecord> {
  if (!file.name.toLowerCase().endsWith(".zip")) {
    return Promise.reject(new Error("Only .zip archives are accepted."));
  }
  if (file.size === 0) {
    return Promise.reject(new Error("Selected ZIP archive is empty."));
  }
  if (file.size > MAX_REPO_ZIP_BYTES) {
    return Promise.reject(new Error("ZIP archive exceeds the 30 MB size limit."));
  }
  const formData = new FormData();
  formData.append("file", file);
  formData.append("workspace_type", workspaceType);
  formData.append("project_id", projectId);
  formData.append("authorized", String(authorized));

  return uploadWithProgress<RepoAnalysisRecord>(
    "/api/v1/repositories/upload-zip",
    formData,
    onProgress
  );
}

export function updateRepositoryAnalysis(
  repoId: string,
  payload: {
    architecture_summary?: string;
    dependencies?: string[];
    api_endpoints?: string[];
    database_models?: string[];
    implemented_features?: string[];
  }
): Promise<RepoAnalysisRecord> {
  return apiRequest<RepoAnalysisRecord>(`/api/v1/repositories/${repoId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteRepositoryAnalysis(repoId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/repositories/${repoId}`, { method: "DELETE" });
}

export interface AIStatusResponse {
  default_provider: "gemini" | "openai";
  gemini: { configured: boolean; model: string };
  openai: { configured: boolean; model: string };
}

export interface PlacedScreenshot {
  id: string;
  figure_label: string;
  title: string;
  caption: string;
}

export interface ReportChapterRecord {
  id: string;
  draft_id: string;
  order_index: number;
  section_key: string;
  title: string;
  include_in_report: boolean;
  status: string;
  content_markdown: string;
  mermaid_diagram: string;
  placed_screenshots: PlacedScreenshot[];
  missing_flags: string[];
  error_message: string;
  prompt_tokens: number;
  completion_tokens: number;
  updated_at: string;
}

export interface ReportDraftRecord {
  id: string;
  project_id: string;
  status: string;
  tone: "formal_academic" | "technical_concise" | "engineering_detailed";
  target_pages: number;
  content_length: "concise" | "standard" | "comprehensive";
  writing_sample: string;
  missing_info: string[];
  total_prompt_tokens: number;
  total_completion_tokens: number;
  cancel_requested: boolean;
  chapters: ReportChapterRecord[];
  created_at: string;
  updated_at: string;
}

export function getAIStatus(): Promise<AIStatusResponse> {
  return apiRequest<AIStatusResponse>("/api/v1/ai/status");
}

export function getLatestReportDraft(
  projectId: string
): Promise<ReportDraftRecord | null> {
  return apiRequest<ReportDraftRecord | null>(
    `/api/v1/reports/by-project/${encodeURIComponent(projectId)}`
  );
}

export function getReportDraft(draftId: string): Promise<ReportDraftRecord> {
  return apiRequest<ReportDraftRecord>(`/api/v1/reports/${draftId}`);
}

export function createReportOutline(payload: {
  project_id: string;
  tone: string;
  target_pages: number;
  content_length: string;
  writing_sample: string;
}): Promise<ReportDraftRecord> {
  return apiRequest<ReportDraftRecord>("/api/v1/reports/outline", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateReportOutline(
  draftId: string,
  payload: {
    tone?: string;
    target_pages?: number;
    content_length?: string;
    writing_sample?: string;
    chapters: Array<{
      id?: string;
      section_key: string;
      title: string;
      include_in_report: boolean;
    }>;
  }
): Promise<ReportDraftRecord> {
  return apiRequest<ReportDraftRecord>(`/api/v1/reports/${draftId}/outline`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function startReportGeneration(
  draftId: string,
  provider?: "gemini" | "openai" | "auto"
): Promise<ReportDraftRecord> {
  return apiRequest<ReportDraftRecord>(`/api/v1/reports/${draftId}/generate`, {
    method: "POST",
    body: JSON.stringify({ provider: provider ?? null }),
  });
}

export function cancelReportGeneration(draftId: string): Promise<ReportDraftRecord> {
  return apiRequest<ReportDraftRecord>(`/api/v1/reports/${draftId}/cancel`, {
    method: "POST",
  });
}

export function retryFailedChapters(
  draftId: string,
  provider?: "gemini" | "openai" | "auto"
): Promise<ReportDraftRecord> {
  return apiRequest<ReportDraftRecord>(`/api/v1/reports/${draftId}/retry-failed`, {
    method: "POST",
    body: JSON.stringify({ provider: provider ?? null }),
  });
}

export function regenerateReportChapter(
  draftId: string,
  chapterId: string,
  provider?: "gemini" | "openai" | "auto"
): Promise<ReportDraftRecord> {
  return apiRequest<ReportDraftRecord>(
    `/api/v1/reports/${draftId}/chapters/${chapterId}/regenerate`,
    {
      method: "POST",
      body: JSON.stringify({ provider: provider ?? null }),
    }
  );
}

export function updateReportChapter(
  draftId: string,
  chapterId: string,
  contentMarkdown: string
): Promise<ReportDraftRecord> {
  return apiRequest<ReportDraftRecord>(
    `/api/v1/reports/${draftId}/chapters/${chapterId}`,
    {
      method: "PATCH",
      body: JSON.stringify({ content_markdown: contentMarkdown }),
    }
  );
}

export interface DiscoveredPaper {
  source: "crossref" | "openalex";
  title: string;
  authors: string[];
  year: number | null;
  doi: string;
  venue: string;
  abstract: string;
  has_full_text: boolean;
}

export interface CitationRecord {
  id: string;
  project_id: string;
  source: "crossref" | "openalex" | "manual";
  title: string;
  authors: string[];
  year: number | null;
  doi: string;
  venue: string;
  abstract: string;
  approved: boolean;
  has_full_text: boolean;
  citation_key: string;
  created_at: string;
}

export interface PaperSectionRecord {
  id: string;
  draft_id: string;
  order_index: number;
  section_key: string;
  title: string;
  include_in_paper: boolean;
  status: string;
  content_markdown: string;
  data_table_markdown: string;
  mermaid_chart: string;
  missing_flags: string[];
  error_message: string;
  prompt_tokens: number;
  completion_tokens: number;
  updated_at: string;
}

export interface PaperDraftRecord {
  id: string;
  project_id: string;
  status: string;
  venue_format: "ieee" | "acm" | "apa" | "lncs";
  citation_style: "ieee" | "acm" | "apa" | "lncs" | "bibtex";
  research_questions: string;
  datasets: string;
  experimental_methodology: string;
  user_results: string;
  keywords: string;
  ai_disclosure: boolean;
  missing_info: string[];
  total_prompt_tokens: number;
  total_completion_tokens: number;
  cancel_requested: boolean;
  sections: PaperSectionRecord[];
  created_at: string;
  updated_at: string;
}

export function searchAcademicPapers(params: {
  q: string;
  yearFrom?: number;
  yearTo?: number;
  source?: "all" | "crossref" | "openalex";
}): Promise<DiscoveredPaper[]> {
  const qs = new URLSearchParams({ q: params.q });
  if (params.yearFrom) qs.set("year_from", String(params.yearFrom));
  if (params.yearTo) qs.set("year_to", String(params.yearTo));
  if (params.source) qs.set("source", params.source);
  return apiRequest<DiscoveredPaper[]>(`/api/v1/citations/search?${qs.toString()}`);
}

export function verifyDoi(doi: string): Promise<DiscoveredPaper> {
  return apiRequest<DiscoveredPaper>(
    `/api/v1/citations/verify-doi?doi=${encodeURIComponent(doi)}`
  );
}

export function listCitations(projectId: string): Promise<CitationRecord[]> {
  return apiRequest<CitationRecord[]>(
    `/api/v1/citations?project_id=${encodeURIComponent(projectId)}`
  );
}

export function addCitation(payload: {
  project_id: string;
  source: "crossref" | "openalex" | "manual";
  title: string;
  authors: string[];
  year: number | null;
  doi: string;
  venue: string;
  abstract: string;
  approved: boolean;
  has_full_text: boolean;
}): Promise<CitationRecord> {
  return apiRequest<CitationRecord>("/api/v1/citations", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateCitation(
  citationId: string,
  payload: { approved?: boolean }
): Promise<CitationRecord> {
  return apiRequest<CitationRecord>(`/api/v1/citations/${citationId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteCitation(citationId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/citations/${citationId}`, { method: "DELETE" });
}

export function getLatestPaperDraft(
  projectId: string
): Promise<PaperDraftRecord | null> {
  return apiRequest<PaperDraftRecord | null>(
    `/api/v1/papers/by-project/${encodeURIComponent(projectId)}`
  );
}

export function getPaperDraft(draftId: string): Promise<PaperDraftRecord> {
  return apiRequest<PaperDraftRecord>(`/api/v1/papers/${draftId}`);
}

export function createPaperOutline(payload: {
  project_id: string;
  venue_format: string;
  citation_style: string;
  research_questions: string;
  datasets: string;
  experimental_methodology: string;
  user_results: string;
  keywords: string;
  ai_disclosure: boolean;
}): Promise<PaperDraftRecord> {
  return apiRequest<PaperDraftRecord>("/api/v1/papers/outline", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updatePaperOutline(
  draftId: string,
  payload: {
    venue_format?: string;
    citation_style?: string;
    research_questions?: string;
    datasets?: string;
    experimental_methodology?: string;
    user_results?: string;
    keywords?: string;
    ai_disclosure?: boolean;
    sections: Array<{
      id?: string;
      section_key: string;
      title: string;
      include_in_paper: boolean;
    }>;
  }
): Promise<PaperDraftRecord> {
  return apiRequest<PaperDraftRecord>(`/api/v1/papers/${draftId}/outline`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function startPaperGeneration(
  draftId: string,
  provider?: "gemini" | "openai" | "auto"
): Promise<PaperDraftRecord> {
  return apiRequest<PaperDraftRecord>(`/api/v1/papers/${draftId}/generate`, {
    method: "POST",
    body: JSON.stringify({ provider: provider ?? null }),
  });
}

export function cancelPaperGeneration(draftId: string): Promise<PaperDraftRecord> {
  return apiRequest<PaperDraftRecord>(`/api/v1/papers/${draftId}/cancel`, {
    method: "POST",
  });
}

export function retryFailedPaperSections(
  draftId: string,
  provider?: "gemini" | "openai" | "auto"
): Promise<PaperDraftRecord> {
  return apiRequest<PaperDraftRecord>(`/api/v1/papers/${draftId}/retry-failed`, {
    method: "POST",
    body: JSON.stringify({ provider: provider ?? null }),
  });
}

export function regeneratePaperSection(
  draftId: string,
  sectionId: string,
  provider?: "gemini" | "openai" | "auto"
): Promise<PaperDraftRecord> {
  return apiRequest<PaperDraftRecord>(
    `/api/v1/papers/${draftId}/sections/${sectionId}/regenerate`,
    {
      method: "POST",
      body: JSON.stringify({ provider: provider ?? null }),
    }
  );
}

export function updatePaperSection(
  draftId: string,
  sectionId: string,
  contentMarkdown: string
): Promise<PaperDraftRecord> {
  return apiRequest<PaperDraftRecord>(
    `/api/v1/papers/${draftId}/sections/${sectionId}`,
    {
      method: "PATCH",
      body: JSON.stringify({ content_markdown: contentMarkdown }),
    }
  );
}

export interface SavedDocumentSummary {
  draft_id: string;
  project_id: string;
  workspace_type: WorkspaceType;
  title: string;
  status: string;
  section_count: number;
  completed_count: number;
  updated_at: string;
}

export interface SectionVersionRecord {
  id: string;
  workspace_type: WorkspaceType;
  draft_id: string;
  section_id: string;
  content_markdown: string;
  note: string;
  created_at: string;
}

export interface RefineTextResponse {
  original_text: string;
  revised_text: string;
  action: string;
  provider: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
}

export interface QualityCheckResponse {
  repetitive_phrases: string[];
  unsupported_claims: string[];
  missing_evidence: string[];
}

export interface ExportPreflightResponse {
  ready: boolean;
  warnings: string[];
  unsupported_formatting_notes: string[];
  unresolved_review_flags: number;
}

export function listSavedDocuments(
  workspaceType?: WorkspaceType
): Promise<SavedDocumentSummary[]> {
  const qs = workspaceType
    ? `?workspace_type=${encodeURIComponent(workspaceType)}`
    : "";
  return apiRequest<SavedDocumentSummary[]>(`/api/v1/documents${qs}`);
}

export function renameSavedDocument(
  workspaceType: WorkspaceType,
  draftId: string,
  title: string
): Promise<SavedDocumentSummary> {
  return apiRequest<SavedDocumentSummary>(
    `/api/v1/documents/${workspaceType}/${draftId}/rename`,
    {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }
  );
}

export function duplicateSavedDocument(
  workspaceType: WorkspaceType,
  draftId: string
): Promise<SavedDocumentSummary> {
  return apiRequest<SavedDocumentSummary>(
    `/api/v1/documents/${workspaceType}/${draftId}/duplicate`,
    { method: "POST" }
  );
}

export function deleteSavedDocument(
  workspaceType: WorkspaceType,
  draftId: string
): Promise<void> {
  return apiRequest<void>(`/api/v1/documents/${workspaceType}/${draftId}`, {
    method: "DELETE",
  });
}

export function listSectionVersions(
  workspaceType: WorkspaceType,
  draftId: string,
  sectionId: string
): Promise<SectionVersionRecord[]> {
  return apiRequest<SectionVersionRecord[]>(
    `/api/v1/versions/${workspaceType}/${draftId}/${sectionId}`
  );
}

export function restoreSectionVersion(
  workspaceType: WorkspaceType,
  draftId: string,
  sectionId: string,
  versionId: string
): Promise<{ content_markdown: string }> {
  return apiRequest<{ content_markdown: string }>(
    `/api/v1/versions/${workspaceType}/${draftId}/${sectionId}/restore/${versionId}`,
    { method: "POST" }
  );
}

export function refineSelectedText(payload: {
  selected_text: string;
  action: "grammar" | "academic" | "concise" | "clarity" | "precision";
  writing_sample?: string;
  provider?: "gemini" | "openai" | "auto";
}): Promise<RefineTextResponse> {
  return apiRequest<RefineTextResponse>("/api/v1/refine", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function runQualityCheck(text: string): Promise<QualityCheckResponse> {
  return apiRequest<QualityCheckResponse>("/api/v1/quality-check", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export interface RefineAllResponse {
  draft_id: string;
  refined_count: number;
  skipped_count: number;
  refined_sections: string[];
  skipped_sections: string[];
  prompt_tokens: number;
  completion_tokens: number;
}

export function refineFullDocument(
  workspaceType: WorkspaceType,
  draftId: string,
  payload: { force?: boolean; writing_sample?: string; provider?: string } = {}
): Promise<RefineAllResponse> {
  return apiRequest<RefineAllResponse>(
    `/api/v1/documents/${workspaceType}/${draftId}/refine-all`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export function getExportPreflight(
  workspaceType: WorkspaceType,
  draftId: string
): Promise<ExportPreflightResponse> {
  return apiRequest<ExportPreflightResponse>(
    `/api/v1/exports/${workspaceType}/${draftId}/preflight`
  );
}

export function getExportFilePath(
  workspaceType: WorkspaceType,
  draftId: string,
  format: "pdf" | "docx" | "latex"
): string {
  return `/api/v1/exports/${workspaceType}/${draftId}/${format}`;
}

export interface UsageSummary {
  generations_used: number;
  generations_limit: number;
  tokens_used: number;
  token_budget: number;
  uploads_used: number;
  upload_limit: number;
  active_jobs: number;
  max_concurrent_jobs: number;
}

export function getUsageSummary(): Promise<UsageSummary> {
  return apiRequest<UsageSummary>("/api/v1/usage");
}

export function validateInviteCode(
  code: string,
  consume: boolean = false
): Promise<{ valid: boolean }> {
  return authRequest<{ valid: boolean }>("/validate-invite", {
    method: "POST",
    body: JSON.stringify({ code, consume }),
  });
}

export interface AuthConfigResponse {
  mode: "demo" | "supabase" | "local";
  supabase_configured: boolean;
  dev_bypass_active: boolean;
  invite_only: boolean;
  demo_access_enabled: boolean;
}

async function authRequest<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/auth${path}`, {
      ...init,
      cache: "no-store",
      signal: AbortSignal.timeout(75000),
      headers: {
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
    if (!response.ok) throw new AuthError(response.status);
    return response.status === 204 ? undefined as T : await response.json();
  } catch (error) {
    throw error instanceof AuthError ? error : new AuthError(0);
  }
}

export function getAuthConfig() {
  return authRequest<AuthConfigResponse>("/config");
}

export function verifySession(token?: string) {
  return authRequest<{ id: string; email: string }>("/me", {}, token);
}

export function createDemoSession(passcode: string, resume?: string) {
  return authRequest<DemoCredentials>("/demo-session", {
    method: "POST",
    body: JSON.stringify({ passcode, resume_token: resume }),
  });
}

export function logoutDemo(token: string) {
  return authRequest<void>("/demo-logout", { method: "POST" }, token);
}

export interface ValidationIssue {
  severity: "error" | "warning" | "heuristic";
  category: string;
  section_key: string;
  section_title: string;
  message: string;
  suggestion: string;
}

export interface PaperValidationResponse {
  draft_id: string;
  generation_status: string;
  review_ready: boolean;
  human_review_ready: boolean;
  submission_ready: boolean;
  unresolved_review_flags: number;
  error_count: number;
  warning_count: number;
  heuristic_count: number;
  issues: ValidationIssue[];
  llm_consistency_notes: string;
}

export function uploadCitationPdf(
  citationId: string,
  file: File,
  onProgress?: (percent: number) => void
): Promise<CitationRecord> {
  const formData = new FormData();
  formData.append("file", file);
  return uploadWithProgress<CitationRecord>(
    `/api/v1/citations/${citationId}/upload-pdf`,
    formData,
    onProgress
  );
}

export function validatePaperDraft(
  draftId: string,
  llmReview: boolean = false
): Promise<PaperValidationResponse> {
  return apiRequest<PaperValidationResponse>(
    `/api/v1/papers/${draftId}/validate?llm_review=${llmReview}`,
    { method: "POST" }
  );
}
