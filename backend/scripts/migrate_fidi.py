"""Copia opcional de la evidencia FIDI desde PostgreSQL local a Neon vacío."""

import argparse
import warnings
from getpass import GetPassWarning, getpass

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from app.config import neon_url
from app.db import engine
from app.models import Base


PROJECTS = {
    3: "Portal de afiliados · Recuperación de acceso",
    4: "Gestión académica · Entrega de trabajos",
}
NEEDS = {4: 3, 5: 4}
TABLES = Base.metadata.sorted_tables


class MigrationError(Exception):
    """Solo mensajes seguros para mostrar en la terminal."""


def read_evidence(db: Connection) -> dict[str, list[dict]]:
    # Los identificadores se pueden reutilizar al reiniciar la base.
    # Limitar también la necesidad y el modelo evita incluir otros ensayos.
    def rows(name, condition):
        table = Base.metadata.tables[name]
        result = db.execute(select(table).where(condition(table.c)).order_by(*table.primary_key))
        return [dict(row) for row in result.mappings()]

    projects = rows("projects", lambda c: c.id.in_(PROJECTS))
    needs = rows("needs", lambda c: c.id.in_(NEEDS))
    if ({p["id"]: p["name"] for p in projects} != PROJECTS
            or {n["id"]: n["project_id"] for n in needs} != NEEDS):
        raise MigrationError("Los proyectos y necesidades locales no corresponden al informe FIDI.")

    calls = rows("ai_executions", lambda c: (
        c.id.between(5, 10) & c.need_id.in_(NEEDS)
        & (c.model == "gpt-4o-mini-2024-07-18") & (c.status == "SUCCESS")
    ))
    call_ids = {x["id"] for x in calls}
    prompts = {x["prompt_version_id"] for x in calls}
    requirements = rows("requirements", lambda c: (
        c.need_id.in_(NEEDS) & c.ai_execution_id.in_(call_ids) & (c.status == "APPROVED")
    ))
    req_ids = {r["id"] for r in requirements}
    criteria = rows("acceptance_criteria", lambda c: c.requirement_id.in_(req_ids))
    cases = rows("test_cases", lambda c: (
        c.requirement_id.in_(req_ids) & c.ai_execution_id.in_(call_ids) & c.id.between(5, 20)
    ))
    case_ids = {t["id"] for t in cases}
    links = rows("test_case_criteria", lambda c: c.test_case_id.in_(case_ids))
    steps = rows("test_case_steps", lambda c: c.test_case_id.in_(case_ids))
    if tuple(map(len, (calls, requirements, criteria, cases, links, steps))) != (6, 4, 6, 16, 18, 37):
        raise MigrationError("Los registros locales están incompletos o difieren del informe FIDI.")
    return {
        "projects": projects, "needs": needs,
        "prompt_versions": rows("prompt_versions", lambda c: c.id.in_(prompts)),
        "ai_executions": calls, "requirements": requirements, "acceptance_criteria": criteria,
        "test_cases": cases, "test_case_steps": steps, "test_case_criteria": links,
        "human_reviews": rows("human_reviews", lambda c: (
            c.requirement_id.in_(req_ids) | c.test_case_id.in_(case_ids)
        )),
    }


def copy_evidence(source: Connection, target: Connection, *, apply: bool) -> None:
    """El llamador controla las transacciones de ambas conexiones."""
    if source.dialect.name == "postgresql":
        source.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    revision = "SELECT version_num FROM alembic_version"
    if source.exec_driver_sql(revision).scalar_one() != target.exec_driver_sql(revision).scalar_one():
        raise MigrationError("Las versiones de Alembic no coinciden. Actualiza ambos esquemas.")
    evidence = read_evidence(source)
    if apply and target.dialect.name == "postgresql":
        names = ", ".join(t.name for t in TABLES)
        target.exec_driver_sql(f"LOCK TABLE {names} IN SHARE ROW EXCLUSIVE MODE NOWAIT")
    if any(target.execute(select(t).limit(1)).first() is not None for t in TABLES):
        raise MigrationError("Neon ya contiene datos. Se requiere un destino vacío.")
    if not apply:
        return
    for table in TABLES:
        records = evidence.get(table.name)
        if not records:
            continue
        target.execute(table.insert(), records)
        if target.dialect.name == "postgresql" and "id" in table.c:
            # Alembic crea SERIAL. RESTART se revierte con la transacción, a diferencia de setval.
            next_id = max(row["id"] for row in records) + 1
            target.exec_driver_sql(f"ALTER SEQUENCE {table.name}_id_seq RESTART WITH {next_id}")
    if read_evidence(target) != evidence:
        raise MigrationError("Falló la comprobación de los datos. Se cancela la copia.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Guardar en Neon tras validar.")
    args = parser.parse_args()
    if engine.url.get_backend_name() != "postgresql" or engine.url.host not in {"db", "localhost", "127.0.0.1"}:
        raise SystemExit("El origen debe ser PostgreSQL local. Ejecuta el comando desde Docker Compose.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            try:
                url = neon_url(getpass("URL directa de Neon (entrada oculta): "))
            except ValueError:
                raise MigrationError("URL de Neon inválida. Usa la conexión directa con SSL.") from None
        target = create_engine(url, connect_args={"connect_timeout": 15}, hide_parameters=True)
        with engine.connect() as local, target.begin() as remote:
            copy_evidence(local, remote, apply=args.apply)
    except MigrationError as exc:
        raise SystemExit(str(exc)) from None
    except (GetPassWarning, EOFError, KeyboardInterrupt):
        raise SystemExit("Operación cancelada. Usa una terminal interactiva.") from None
    except (SQLAlchemyError, OSError, ValueError):
        raise SystemExit("Verifica la conexión, los permisos y las migraciones de ambas bases.") from None
    print("Evidencia FIDI verificada. 2 proyectos, 4 requisitos, 6 criterios y 16 casos.")
    print("Copia confirmada en Neon." if args.apply else "Sin cambios. Usa --apply para copiar.")


if __name__ == "__main__":
    main()
