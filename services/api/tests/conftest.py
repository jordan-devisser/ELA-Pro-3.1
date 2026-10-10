import os
import sys
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

TEST_ENV = {
    "DATABASE_URL": "postgresql+psycopg2://test_user:test_password@localhost:5432/test_db",
    "ENTRA_ISSUER": "https://login.microsoftonline.com/test-tenant-id/v2.0",
    "ENTRA_JWKS_URL": "https://login.microsoftonline.com/test-tenant-id/discovery/v2.0/keys",
    "ENTRA_API_AUDIENCE": "api://test-api-client-id",
    "ENTRA_REQUIRED_SCOPE": "access_as_user",
    "CORS_ORIGINS": '["http://localhost:5173"]',
    "ENVIRONMENT": "test",
    "GEMINI_API_KEY": "test-gemini-api-key",
}

for key, value in TEST_ENV.items():
    os.environ[key] = value

@pytest.fixture(autouse=True)
def clear_settings_cache():
    from app.core.settings import get_settings

    # Clear cache before test
    get_settings.cache_clear()

    # Wait for test to complete
    yield

    # Clear cache after test
    get_settings.cache_clear()