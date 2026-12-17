import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DEMO_TOKENS = {
    "ALDER_FEED_TOKEN": "test-alder-feed",
    "BIRCH_FEED_TOKEN": "test-birch-feed",
    "ALDER_OPS_TOKEN": "test-alder-ops",
    "ALDER_FIN_TOKEN": "test-alder-fin",
    "BIRCH_OPS_TOKEN": "test-birch-ops",
    "BIRCH_FIN_TOKEN": "test-birch-fin",
}
for key, value in DEMO_TOKENS.items():
    os.environ[key] = value

test_database_url = os.getenv("TEST_DATABASE_URL")
test_direct_database_url = os.getenv("TEST_DIRECT_DATABASE_URL")
if not test_database_url or not test_direct_database_url:
    raise RuntimeError(
        "Set TEST_DATABASE_URL and TEST_DIRECT_DATABASE_URL to a dedicated disposable PostgreSQL test database"
    )
os.environ["DATABASE_URL"] = test_database_url
os.environ["DIRECT_DATABASE_URL"] = test_direct_database_url

from app.main import app  # noqa: E402
from scripts.migrate import migrate  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated_schema() -> None:
    migrate()


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def clean_database() -> None:
    import psycopg

    with psycopg.connect(os.environ["DIRECT_DATABASE_URL"]) as connection:
        connection.execute("TRUNCATE TABLE document_events, documents")


@pytest.fixture
def token() -> dict[str, str]:
    return {key: value for key, value in DEMO_TOKENS.items()}


@pytest.fixture
def headers(token: dict[str, str]):
    def make(role: str = "ALDER_FEED_TOKEN") -> dict[str, str]:
        return {"Authorization": f"Bearer {token[role]}"}

    return make
