import os
from pathlib import Path
from urllib.parse import urlsplit
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


def _valid_auth_origin(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return bool(parts.scheme == "https" and parts.hostname and parts.username is None
                    and not any(c.isspace() for c in url) and not parts.query
                    and not parts.fragment and not parts.path and parts.port != 0)
    except ValueError:
        return False


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    app_name: str = "ScholarForge AI API"
    app_version: str = "0.2.0"
    app_env: str = "production"
    dev_auth_bypass: bool = False
    api_port: int = 8002
    build_revision: str = Field(default_factory=lambda: os.getenv("RENDER_GIT_COMMIT", "")[:12])
    serve_static_dir: str = ""
    hosted_demo_mode: bool = False
    trusted_proxy_cidrs: str = ""
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Usage & cost limits
    daily_generation_limit: int = 20
    daily_token_budget: int = 100_000
    global_daily_token_budget: int = 1_000_000
    daily_upload_limit: int = 30
    max_concurrent_jobs_per_user: int = 2
    max_storage_bytes_per_user: int = 250 * 1024 * 1024  # 250 MB
    invite_only_signup: bool = True
    enforce_invite_allowlist: bool = False
    beta_invite_codes: str = ""

    # Local SQLite & isolated file storage (kept outside Git)
    data_dir: Path = BASE_DIR / "data"
    max_pdf_size_bytes: int = 20 * 1024 * 1024  # 20 MB
    max_supporting_size_bytes: int = 10 * 1024 * 1024  # 10 MB
    max_screenshot_size_bytes: int = 10 * 1024 * 1024  # 10 MB
    max_repo_zip_bytes: int = 30 * 1024 * 1024  # 30 MB
    max_repo_extracted_bytes: int = 60 * 1024 * 1024  # 60 MB
    max_repo_files: int = 2000
    max_capture_pages: int = 8
    max_image_pixels: int = 16_000_000
    max_image_dimension: int = 6000
    allow_website_capture: bool = False
    heavy_task_concurrency: int = 1
    heavy_task_per_user: int = 1
    heavy_task_wait_seconds: float = 2.0
    heavy_operation_timeout_seconds: float = 60.0

    # Persistent cloud database & S3-compatible object storage (Neon Free)
    database_url: str = ""
    object_storage_endpoint_url: str = ""
    object_storage_bucket: str = ""
    object_storage_region: str = "us-east-1"
    object_storage_access_key_id: str = ""
    object_storage_secret_access_key: str = ""

    # Supabase Auth & future storage/DB
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    demo_access_code: str = ""
    demo_jwt_secret: str = ""

    # Server-side AI configuration (never exposed to frontend)
    ai_provider: str = "gemini"  # gemini | openai
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    ai_timeout_seconds: float = 45.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def auth_mode(self) -> str:
        """Resolve one complete profile, without an implicit fallback or key priority."""
        env = self.app_env.strip().lower()
        demo = self.demo_access_code.strip()
        key = self.demo_jwt_secret.strip()
        url = self.supabase_url.strip()
        local_key = self.supabase_jwt_secret.strip()
        remote_key = self.supabase_service_role_key.strip()
        external = bool(url or local_key or remote_key)
        if self.dev_auth_bypass:
            if env == "development" and not (external or demo or key or self.enforce_invite_allowlist):
                return "local"
        elif env in {"development", "production"}:
            if (((demo and len(demo) <= 128 and demo != key) or (self.hosted_demo_mode and not demo))
                    and len(key.encode()) >= 32
                    and not external and not self.enforce_invite_allowlist):
                return "demo"
            if (not (demo or key) and _valid_auth_origin(url.rstrip("/"))
                    and bool(local_key) != bool(remote_key)
                    and (not local_key or len(local_key.encode()) >= 32)
                    and (not self.enforce_invite_allowlist or self.invite_only_signup)):
                return "supabase"
        raise RuntimeError(
            "Authentication configuration is incomplete or conflicting. "
            "Choose explicit loopback development, isolated demo or Supabase."
        )

    @property
    def invite_required(self) -> bool:
        # A legacy false allowlist switch cannot disable an invite-only deployment.
        return self.auth_mode == "supabase" and self.invite_only_signup

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def use_postgres(self) -> bool:
        return self.database_url.strip().startswith(("postgresql://", "postgres://"))

    @property
    def use_object_storage(self) -> bool:
        return bool(
            self.object_storage_endpoint_url.strip()
            and self.object_storage_bucket.strip()
            and self.object_storage_access_key_id.strip()
            and self.object_storage_secret_access_key.strip()
        )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scholarforge.db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"


settings = Settings()
