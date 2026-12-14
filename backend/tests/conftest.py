"""Aislar credenciales y datos antes de que cualquier prueba importe la aplicación."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy.engine import make_url


test_database = os.environ.get("SDLC_TEST_DATABASE_URL")
db_directory = TemporaryDirectory(prefix="sdlc-ai-tests-")
if test_database:
    url = make_url(test_database)
    if url.get_backend_name() != "postgresql" or url.database != "sdlc_test":
        raise RuntimeError("SDLC_TEST_DATABASE_URL debe apuntar a PostgreSQL sdlc_test")
os.environ["DATABASE_URL"] = test_database or f"sqlite:///{(Path(db_directory.name) / 'test.db').as_posix()}"
os.environ["AI_API_KEY"] = ""
os.environ.pop("AI_API_KEY_FILE", None)
os.environ["AI_MODE"] = "demo"
os.environ["REVIEWER_TOKENS"] = "{}"


def pytest_sessionfinish(session, exitstatus):
    from app.db import engine

    engine.dispose()
    db_directory.cleanup()
