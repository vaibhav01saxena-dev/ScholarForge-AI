"""The offline test suite explicitly opts in to a single-user loopback profile."""
import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    for key, value in dict(
        data_dir=tmp_path, app_env="development", dev_auth_bypass=True,
        supabase_url="", supabase_jwt_secret="", supabase_service_role_key="",
        demo_access_code="", demo_jwt_secret="", enforce_invite_allowlist=False,
        invite_only_signup=False, beta_invite_codes="", trusted_proxy_cidrs="",
        gemini_api_key="", openai_api_key="",
    ).items():
        monkeypatch.setattr(settings, key, value)
