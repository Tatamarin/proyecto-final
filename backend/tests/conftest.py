"""Aislar credenciales y datos antes de que cualquier prueba importe la aplicación."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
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
os.environ["APP_ENV"] = "local"
os.environ["RENDER"] = "false"
os.environ.pop("RENDER_EXTERNAL_URL", None)


@pytest.fixture
def empty_database():
    from app.db import Base, engine

    if engine.dialect.name == "postgresql":
        assert engine.url.database == "sdlc_test"
        tables = ", ".join(engine.dialect.identifier_preparer.quote(t.name) for t in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.exec_driver_sql(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
        return
    assert engine.dialect.name == "sqlite" and Path(engine.url.database).name == "test.db"
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def pytest_sessionfinish(session, exitstatus):
    from app.db import engine

    engine.dispose()
    db_directory.cleanup()
