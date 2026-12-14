from typing import Literal
from pydantic import BaseModel, Field, field_validator

WorkspaceType = Literal["project_report", "research_paper"]
WorkspaceScope = Literal["shared", "project_report", "research_paper"]


class DetectedSection(BaseModel):
    id: str
    level: int = Field(ge=1, le=4)
    number: str = ""
    title: str = Field(min_length=1, max_length=240)
    page: int = Field(ge=1)


class PageDimensions(BaseModel):
    width_pt: float
    height_pt: float
    width_mm: float
    height_mm: float
    paper_size: str


class MarginsPt(BaseModel):
    top: float | None = None
    bottom: float | None = None
    left: float | None = None
    right: float | None = None


class TypographyProfile(BaseModel):
    body_font_size_pt: float | None = None
    heading_font_sizes_pt: list[float] = Field(default_factory=list)
    font_families: list[str] = Field(default_factory=list)


class CitationProfile(BaseModel):
    detected_style: str = "unknown"
    patterns_found: list[str] = Field(default_factory=list)
    sample_count: int = 0


class TemplateProfile(BaseModel):
    document_class: str = "academic_document"
    page_count: int = 0
    page_dimensions: PageDimensions | None = None
    margins_pt: MarginsPt = Field(default_factory=MarginsPt)
    typography: TypographyProfile = Field(default_factory=TypographyProfile)
    citation_profile: CitationProfile = Field(default_factory=CitationProfile)
    table_count: int = 0
    detected_sections: list[DetectedSection] = Field(default_factory=list)
    is_scanned: bool = False
    extraction_limitations: list[str] = Field(default_factory=list)
    guidance_note: str = (
        "Use this profile for structural and formatting guidance only; "
        "do not copy source text."
    )


class PagePreview(BaseModel):
    page: int
    char_count: int
    excerpt: str


class ReferenceDocumentResponse(BaseModel):
    id: str
    workspace_scope: WorkspaceScope
    original_filename: str
    file_size: int
    page_count: int
    is_scanned: bool
    extraction_status: str
    template_profile: TemplateProfile
    page_previews: list[PagePreview] = Field(default_factory=list)
    created_at: str
    updated_at: str


class UpdateTemplateStructureRequest(BaseModel):
    document_class: str | None = Field(default=None, max_length=80)
    detected_sections: list[DetectedSection]


class SupportingDocResponse(BaseModel):
    id: str
    project_id: str
    original_filename: str
    file_size: int
    mime_type: str
    notes: str
    created_at: str


class ProjectCreateRequest(BaseModel):
    workspace_type: WorkspaceType
    title: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=4000)
    objectives: str = Field(default="", max_length=4000)
    problem_statement: str = Field(default="", max_length=4000)
    tech_stack: str = Field(default="", max_length=2000)
    implemented_features: str = Field(default="", max_length=4000)
    student_name: str = Field(default="", max_length=300)
    student_id: str = Field(default="", max_length=120)
    university: str = Field(default="", max_length=300)
    department: str = Field(default="", max_length=300)
    supervisor_name: str = Field(default="", max_length=300)
    custom_instructions: str = Field(default="", max_length=4000)
    venue_format: str = Field(default="ieee", max_length=80)
    citation_style: str = Field(default="ieee", max_length=80)
    report_template: str = Field(default="engineering-capstone", max_length=80)
    reference_ids: list[str] = Field(default_factory=list)


class ProjectUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    objectives: str | None = Field(default=None, max_length=4000)
    problem_statement: str | None = Field(default=None, max_length=4000)
    tech_stack: str | None = Field(default=None, max_length=2000)
    implemented_features: str | None = Field(default=None, max_length=4000)
    student_name: str | None = Field(default=None, max_length=300)
    student_id: str | None = Field(default=None, max_length=120)
    university: str | None = Field(default=None, max_length=300)
    department: str | None = Field(default=None, max_length=300)
    supervisor_name: str | None = Field(default=None, max_length=300)
    custom_instructions: str | None = Field(default=None, max_length=4000)
    venue_format: str | None = Field(default=None, max_length=80)
    citation_style: str | None = Field(default=None, max_length=80)
    report_template: str | None = Field(default=None, max_length=80)
    reference_ids: list[str] | None = None


class ProjectResponse(BaseModel):
    id: str
    workspace_type: WorkspaceType
    title: str
    description: str
    objectives: str
    problem_statement: str
    tech_stack: str
    implemented_features: str
    student_name: str
    student_id: str
    university: str
    department: str
    supervisor_name: str
    custom_instructions: str
    venue_format: str
    citation_style: str
    report_template: str
    reference_ids: list[str] = Field(default_factory=list)
    supporting_docs: list[SupportingDocResponse] = Field(default_factory=list)
    created_at: str
    updated_at: str


class ScreenshotCaptureRequest(BaseModel):
    url: str = Field(min_length=4, max_length=1000)
    paths: list[str] = Field(default_factory=list)
    max_pages: int = Field(default=3, ge=1, le=8)
    workspace_type: WorkspaceScope = "shared"
    project_id: str | None = None
    authorized: bool = False


class ScreenshotUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    selected: bool | None = None


class ScreenshotResponse(BaseModel):
    id: str
    workspace_type: WorkspaceScope
    project_id: str | None
    source_type: Literal["captured", "uploaded"]
    page_url: str
    page_path: str
    title: str
    description: str
    headings: list[str] = Field(default_factory=list)
    ui_features: list[str] = Field(default_factory=list)
    content_excerpt: str
    file_size: int
    mime_type: str
    selected: bool
    created_at: str
    updated_at: str


class RepoAnalyzeUrlRequest(BaseModel):
    repo_url: str = Field(min_length=10, max_length=500)
    workspace_type: WorkspaceType
    project_id: str
    authorized: bool = False


class RepoAnalysisUpdateRequest(BaseModel):
    architecture_summary: str | None = Field(default=None, max_length=2000)
    dependencies: list[str] | None = None
    api_endpoints: list[str] | None = None
    database_models: list[str] | None = None
    implemented_features: list[str] | None = None


class RepoAnalysisResponse(BaseModel):
    id: str
    workspace_type: WorkspaceType
    project_id: str
    source_type: Literal["github_url", "zip_upload"]
    source_label: str
    readme_summary: str
    directory_tree: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    architecture_summary: str
    api_endpoints: list[str] = Field(default_factory=list)
    database_models: list[str] = Field(default_factory=list)
    implemented_features: list[str] = Field(default_factory=list)
    files_scanned: int
    files_skipped: int
    created_at: str
    updated_at: str


class ReportOutlineCreateRequest(BaseModel):
    project_id: str
    tone: Literal["formal_academic", "technical_concise", "engineering_detailed"] = "formal_academic"
    target_pages: int = Field(default=25, ge=5, le=120)
    content_length: Literal["concise", "standard", "comprehensive"] = "standard"
    writing_sample: str = Field(default="", max_length=2000)


class OutlineChapterItem(BaseModel):
    id: str | None = None
    section_key: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    include_in_report: bool = True


class ReportOutlineUpdateRequest(BaseModel):
    tone: Literal["formal_academic", "technical_concise", "engineering_detailed"] | None = None
    target_pages: int | None = Field(default=None, ge=5, le=120)
    content_length: Literal["concise", "standard", "comprehensive"] | None = None
    writing_sample: str | None = Field(default=None, max_length=2000)
    expected_revision: int | None = None
    chapters: list[OutlineChapterItem]


class ReportGenerateRequest(BaseModel):
    provider: Literal["gemini", "openai", "auto"] | None = None
    overwrite_existing: bool = False
    expected_revision: int | None = None


class ReportChapterUpdateRequest(BaseModel):
    content_markdown: str = Field(max_length=50000)
    expected_revision: int | None = None


class PlacedScreenshot(BaseModel):
    id: str
    figure_label: str
    title: str
    caption: str


class ReportChapterResponse(BaseModel):
    id: str
    draft_id: str
    order_index: int
    section_key: str
    title: str
    include_in_report: bool
    status: str
    content_markdown: str
    mermaid_diagram: str
    placed_screenshots: list[PlacedScreenshot] = Field(default_factory=list)
    missing_flags: list[str] = Field(default_factory=list)
    error_message: str
    prompt_tokens: int
    completion_tokens: int
    safe_to_apply: bool = True
    invariant_warnings: list[str] = Field(default_factory=list)
    revision: int = 1
    updated_at: str


class ReportDraftResponse(BaseModel):
    id: str
    project_id: str
    title: str = ""
    revision: int = 1
    status: str
    tone: str
    target_pages: int
    content_length: str
    writing_sample: str
    missing_info: list[str] = Field(default_factory=list)
    total_prompt_tokens: int
    total_completion_tokens: int
    cancel_requested: bool
    chapters: list[ReportChapterResponse] = Field(default_factory=list)
    created_at: str
    updated_at: str


class DiscoveredPaper(BaseModel):
    source: Literal["crossref", "openalex"]
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    doi: str = ""
    venue: str = ""
    abstract: str = ""
    has_full_text: bool = False


class CitationCreateRequest(BaseModel):
    project_id: str
    source: Literal["crossref", "openalex", "manual"] = "manual"
    title: str = Field(min_length=1, max_length=400)
    authors: list[str] = Field(default_factory=list)
    year: int | None = Field(default=None, ge=1800, le=2100)
    doi: str = Field(default="", max_length=200)
    venue: str = Field(default="", max_length=300)
    abstract: str = Field(default="", max_length=4000)
    approved: bool = False
    has_full_text: bool = False


class CitationUpdateRequest(BaseModel):
    approved: bool | None = None
    title: str | None = Field(default=None, max_length=400)
    authors: list[str] | None = None
    year: int | None = Field(default=None, ge=1800, le=2100)
    doi: str | None = Field(default=None, max_length=200)
    venue: str | None = Field(default=None, max_length=300)


class CitationResponse(BaseModel):
    id: str
    project_id: str
    source: Literal["crossref", "openalex", "manual"]
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None
    doi: str
    venue: str
    abstract: str
    approved: bool
    has_full_text: bool
    extraction_status: str = "metadata_only"
    citation_key: str
    created_at: str


class PaperOutlineCreateRequest(BaseModel):
    project_id: str
    venue_format: Literal["ieee", "acm", "apa", "lncs"] = "ieee"
    citation_style: Literal["ieee", "acm", "apa", "lncs", "bibtex"] = "ieee"
    research_questions: str = Field(default="", max_length=3000)
    datasets: str = Field(default="", max_length=2000)
    experimental_methodology: str = Field(default="", max_length=3000)
    user_results: str = Field(default="", max_length=5000)
    keywords: str = Field(default="", max_length=500)
    ai_disclosure: bool = True


class PaperOutlineSectionItem(BaseModel):
    id: str | None = None
    section_key: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    include_in_paper: bool = True


class PaperOutlineUpdateRequest(BaseModel):
    venue_format: Literal["ieee", "acm", "apa", "lncs"] | None = None
    citation_style: Literal["ieee", "acm", "apa", "lncs", "bibtex"] | None = None
    research_questions: str | None = Field(default=None, max_length=3000)
    datasets: str | None = Field(default=None, max_length=2000)
    experimental_methodology: str | None = Field(default=None, max_length=3000)
    user_results: str | None = Field(default=None, max_length=5000)
    keywords: str | None = Field(default=None, max_length=500)
    ai_disclosure: bool | None = None
    expected_revision: int | None = None
    sections: list[PaperOutlineSectionItem]


class PaperSectionUpdateRequest(BaseModel):
    content_markdown: str = Field(max_length=50000)
    expected_revision: int | None = None


class PaperSectionResponse(BaseModel):
    id: str
    draft_id: str
    order_index: int
    section_key: str
    title: str
    include_in_paper: bool
    status: str
    content_markdown: str
    data_table_markdown: str
    mermaid_chart: str
    missing_flags: list[str] = Field(default_factory=list)
    error_message: str
    prompt_tokens: int
    completion_tokens: int
    safe_to_apply: bool = True
    invariant_warnings: list[str] = Field(default_factory=list)
    revision: int = 1
    updated_at: str


class PaperDraftResponse(BaseModel):
    id: str
    project_id: str
    title: str = ""
    revision: int = 1
    status: str
    venue_format: str
    citation_style: str
    research_questions: str
    datasets: str
    experimental_methodology: str
    user_results: str
    keywords: str
    ai_disclosure: bool
    missing_info: list[str] = Field(default_factory=list)
    total_prompt_tokens: int
    total_completion_tokens: int
    cancel_requested: bool
    sections: list[PaperSectionResponse] = Field(default_factory=list)
    created_at: str
    updated_at: str


class SectionVersionResponse(BaseModel):
    id: str
    workspace_type: WorkspaceType
    draft_id: str
    section_id: str
    content_markdown: str
    note: str
    created_at: str


class RefineTextRequest(BaseModel):
    selected_text: str = Field(min_length=3, max_length=4000)
    action: Literal["grammar", "academic", "concise", "clarity", "precision"]
    writing_sample: str = Field(default="", max_length=1500)
    provider: Literal["gemini", "openai", "auto"] | None = None


class RefineTextResponse(BaseModel):
    original_text: str
    revised_text: str
    action: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    safe_to_apply: bool = True
    invariant_warnings: list[str] = Field(default_factory=list)


class QualityCheckRequest(BaseModel):
    text: str = Field(default="", max_length=25000)


class QualityCheckResponse(BaseModel):
    repetitive_phrases: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)


class SavedDocumentSummary(BaseModel):
    draft_id: str
    project_id: str
    workspace_type: WorkspaceType
    title: str
    status: str
    section_count: int
    completed_count: int
    updated_at: str


class RenameDocumentRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)

    @field_validator("title")
    @classmethod
    def _non_blank_title(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Title cannot be empty or whitespace only.")
        return clean


class ExportPreflightResponse(BaseModel):
    ready: bool
    warnings: list[str] = Field(default_factory=list)
    unsupported_formatting_notes: list[str] = Field(default_factory=list)
    unresolved_review_flags: int = 0
    validation_stale: bool = False
    structural_validation_passed: bool = False
    structurally_complete: bool = False
    completed_sections: int = 0
    total_included_sections: int = 0
    draft_status: str = ""
    evidence_requires_review: bool = True
    author_review_required: bool = True
    withdrawn_citations: list[str] = Field(default_factory=list)


class ValidationIssue(BaseModel):
    severity: Literal["error", "warning", "heuristic"]
    category: str
    section_key: str = ""
    section_title: str = ""
    message: str
    suggestion: str = ""


class PaperValidationResponse(BaseModel):
    draft_id: str
    generation_status: str
    review_ready: bool
    human_review_ready: bool
    submission_ready: bool
    generation_completed: bool = False
    structural_validation_passed: bool = False
    evidence_requires_review: bool = True
    author_review_required: bool = True
    content_digest: str = ""
    is_stale: bool = False
    validation_disclaimer: str = (
        "Automated checks verify structural completeness and citation bindings only; "
        "they do not guarantee academic acceptance, factual accuracy, or peer-review readiness."
    )
    unresolved_review_flags: int = 0
    error_count: int
    warning_count: int
    heuristic_count: int
    issues: list[ValidationIssue] = Field(default_factory=list)
    llm_consistency_notes: str = ""
