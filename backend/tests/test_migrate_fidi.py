"""Las pruebas de migración utilizan dos bases aisladas en memoria."""

import pytest
from sqlalchemy import create_engine, select

from app.models import Base
from scripts.migrate_fidi import PROJECTS, MigrationError, copy_evidence, read_evidence


@pytest.fixture
def databases():
    source, target = (create_engine("sqlite://") for _ in range(2))
    for engine in (source, target):
        with engine.begin() as db:
            db.exec_driver_sql("PRAGMA foreign_keys = ON")
            Base.metadata.create_all(db)
            db.exec_driver_sql("CREATE TABLE alembic_version(version_num TEXT)")
            db.exec_driver_sql("INSERT INTO alembic_version VALUES ('test')")
    with source.begin() as db:
        seed(db)
    yield source, target
    source.dispose()
    target.dispose()


def seed(db):
    def insert(table, **row):
        db.execute(Base.metadata.tables[table].insert().values(**row))

    for project, name in PROJECTS.items():
        insert("projects", id=project, name=name)
        insert("needs", id=project + 1, project_id=project, description="Solicitud")
    insert("projects", id=7, name="Proyecto ajeno")
    insert("needs", id=9, project_id=3, description="Otra necesidad privada")
    insert("prompt_versions", id=1, agent_type="REQUIREMENTS", version="v1", template="Prueba")
    for call in range(5, 11):
        insert("ai_executions", id=call, need_id=5 if call in (6, 10) else 4,
               model="gpt-4o-mini-2024-07-18", prompt_version_id=1, input_json={"id": call},
               agent_type="REQUIREMENTS" if call < 7 else "TESTING", status="SUCCESS")
    for i in range(4):
        insert("requirements", id=i + 1, need_id=4 if i < 3 else 5, ai_execution_id=5 if i < 3 else 6,
               code=str(i), type="functional", title="Título", description="Texto", status="APPROVED")
        insert("human_reviews", requirement_id=i + 1, reviewer="REV", action="APPROVED")
    for criterion in range(1, 7):
        insert("acceptance_criteria", id=criterion, requirement_id=min(criterion, 4),
               code=str(criterion), description="Criterio")
    for case in range(5, 21):
        req = (case - 5) // 4 + 1
        insert("test_cases", id=case, requirement_id=req, ai_execution_id=req + 6, code=str(case),
               title="Caso", type="positive", expected_result="Resultado")
        for step in range(3 if case <= 9 else 2):
            insert("test_case_steps", test_case_id=case, step_order=step + 1, description="Paso")
        for criterion in ([4, 5] if case in (17, 20) else [6] if req == 4 else [req]):
            insert("test_case_criteria", test_case_id=case, acceptance_criteria_id=criterion)
    insert("human_reviews", test_case_id=5, reviewer="REV", action="APPROVED")


def test_preview_and_atomic_copy(databases):
    source, target = databases
    with source.connect() as local, target.begin() as remote:
        copy_evidence(local, remote, apply=False)
        assert not remote.exec_driver_sql("SELECT * FROM projects").all()
        copy_evidence(local, remote, apply=True)
        expected = read_evidence(local)
        for table in Base.metadata.sorted_tables:
            stored = remote.execute(select(table).order_by(*table.primary_key)).mappings().all()
            assert stored == expected.get(table.name, [])
        assert len(expected["human_reviews"]) == 5
        assert remote.exec_driver_sql("SELECT count(*) FROM needs").scalar() == 2
        assert local.exec_driver_sql("SELECT count(*) FROM needs").scalar() == 3
        assert remote.exec_driver_sql("SELECT count(*) FROM projects").scalar() == 2
        with pytest.raises(MigrationError, match="vacío"):
            copy_evidence(local, remote, apply=True)


@pytest.mark.parametrize("sql", [
    "UPDATE projects SET name='Proyecto distinto' WHERE id=3",
    "UPDATE ai_executions SET model='demo' WHERE id=5",
    "UPDATE alembic_version SET version_num='anterior'",
])
def test_reject_other_data_or_schema(databases, sql):
    source, target = databases
    with source.begin() as local, target.begin() as remote:
        local.exec_driver_sql(sql)
        with pytest.raises(MigrationError):
            copy_evidence(local, remote, apply=True)
        assert not remote.exec_driver_sql("SELECT * FROM projects").all()


def test_failure_rolls_back_all_tables(databases):
    source, target = databases
    with target.begin() as db:
        db.exec_driver_sql("CREATE TRIGGER change_step AFTER INSERT ON test_case_steps "
                           "BEGIN UPDATE test_case_steps SET description='Cambio'; END")
    with pytest.raises(MigrationError, match="comprobación"):
        with source.connect() as local, target.begin() as remote:
            copy_evidence(local, remote, apply=True)
    with target.connect() as remote:
        assert not remote.exec_driver_sql("SELECT * FROM projects").all()


def test_cli_redacts_invalid_input(monkeypatch):
    import sys
    from scripts import migrate_fidi

    monkeypatch.setattr(sys, "argv", ["migrate_fidi"])
    monkeypatch.setattr(migrate_fidi, "engine", create_engine("postgresql+psycopg://db/local"))
    monkeypatch.setattr(migrate_fidi, "getpass", lambda prompt: "secret-value")
    with pytest.raises(SystemExit) as exc:
        migrate_fidi.main()
    assert "URL de Neon" in str(exc.value) and "secret-value" not in str(exc.value)
