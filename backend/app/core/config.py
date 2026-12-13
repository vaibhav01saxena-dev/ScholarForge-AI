from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    app_name: str = "ScholarForge AI API"
    app_version: str = "0.2.0"
    app_env: str = "development"
    dev_auth_bypass: bool = True
    api_port: int = 8002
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
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scholarforge.db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"


settings = Settings()
