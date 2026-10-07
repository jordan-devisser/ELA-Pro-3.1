"""
This file loads a single, authoritative cached version of settings for the app that is consulted throughout the backend.
Secrets and variables get injected here, either from a local .env file during local development, or by Container Apps Secrets
in production.

Caching the settings object helps avoid parsing the environment every time get_settings() is called across the FastAPI backend.
"""

from functools import lru_cache
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str

    entra_issuer: str
    entra_jwks_url: str
    entra_api_audience: str
    entra_required_scope: str = "access_as_user"

    cors_origins: list[str] = ["http://localhost:5173"]
    environment: str = "local"

    gemini_api_key: str
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_secs: int = 60

    class Config:
        env_file = ".env"

@lru_cache
def get_settings() -> Settings:
    return Settings()