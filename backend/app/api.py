import json
from datetime import timedelta, timezone
from secrets import compare_digest
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .llm import Generation, LLMService, provider_message
from .models import (
    AcceptanceCriteria,
    AIExecution,
    HumanReview,
    Need,
    Project,
    PromptVersion,
    Requirement,
    TestCase,
    TestCaseStep,
    utc_now,
)
from .schemas import (
    NeedIn,
    NeedOut,
    ProjectIn,
    ProjectOut,
    RequirementEdit,
    RequirementsGeneration,
    ReviewDecision,
    TestsGeneration,
)

async def check_browser_origin(request: Request) -> None:
    """En Render se compara con el origen HTTPS público, incluso detrás del proxy."""
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    public_origin = request.app.state.public_origin
    origins = request.headers.getlist("origin")
    expected = public_origin or f"{request.url.scheme}://{request.url.netloc}"
    if (origins or public_origin) and origins != [expected]:
        raise HTTPException(403, "Origen de la solicitud no permitido")


router = APIRouter(dependencies=[Depends(check_browser_origin)])
llm = LLMService()
ReviewerToken = Annotated[str | None, Header(alias="X-SDLC-Reviewer-Token")]


class UnknownAcceptanceCriteria(ValueError):
    pass


def verify_reviewer(decision: ReviewDecision, token: str | None) -> None:
    if settings.uses_live_provider and "reviewer" not in decision.model_fields_set:
        raise HTTPException(422, "Indica el código del revisor para registrar la decisión")
    if not settings.reviewer_tokens:
        return
    expected = settings.reviewer_tokens.get(decision.reviewer)
    if not expected or not token or not compare_digest(token.encode(), expected.get_secret_value().encode()):
        raise HTTPException(401, "Credencial de revisor inválida")


def project_or_404(db: Session, project_id: int) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proyecto no encontrado")
    return project


def requirement_or_404(
    db: Session, requirement_id: int, *, lock: bool = False
) -> Requirement:
    requirement = db.get(Requirement, requirement_id, with_for_update=lock, populate_existing=lock)
    if not requirement:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Requisito no encontrado")
    return requirement


def requirement_payload(requirement: Requirement) -> dict:
    return {
        "id": requirement.id,
        "model": requirement.ai_execution.model if requirement.ai_execution else None,
        "need_id": requirement.need_id,
        "code": requirement.code,
        "type": requirement.type,
        "title": requirement.title,
        "description": requirement.description,
        "priority": requirement.priority,
        "status": requirement.status,
        "acceptance_criteria": [
            {"id": item.id, "code": item.code, "description": item.description}
            for item in requirement.acceptance_criteria
        ],
    }


def test_payload(test: TestCase) -> dict:
    return {
        "id": test.id,
        "model": test.ai_execution.model if test.ai_execution else None,
        "requirement_id": test.requirement_id,
        "code": test.code,
        "title": test.title,
        "type": test.type,
        "preconditions": test.preconditions,
        "test_data": test.test_data,
        "steps": [
            {"order": step.step_order, "description": step.description}
            for step in test.steps
        ],
        "expected_result": test.expected_result,
        "acceptance_criteria_codes": [
            criterion.code for criterion in test.acceptance_criteria
        ],
        "status": test.status,
    }


def prompt_version(db: Session, agent: str) -> PromptVersion:
    version_name, template = llm.prompt(agent)
    version = db.query(PromptVersion).filter_by(
        agent_type=agent, version=version_name
    ).first()
    if not version:
        version = PromptVersion(
            agent_type=agent,
            version=version_name,
            template=template,
        )
        try:
            with db.begin_nested():
                db.add(version)
                db.flush()
        except IntegrityError:
            version = db.query(PromptVersion).filter_by(
                agent_type=agent, version=version_name
            ).one()
    return version


def start_execution(db: Session, agent: str, need_id: int, payload: dict) -> int:
    if settings.production:
        if len(json.dumps(payload, ensure_ascii=False).encode()) > 48 * 1024:
            raise HTTPException(413, "El contexto de generación supera los 48 KiB. Reduce el texto.")
        if db.get_bind().dialect.name == "postgresql":
            # Serializa solo la reserva de cupo, nunca la espera de la respuesta de OpenAI.
            db.execute(text("SELECT pg_advisory_xact_lock(7342159)"))
        today = utc_now().replace(hour=0, minute=0, second=0, microsecond=0)
        used = db.query(AIExecution).filter(
            AIExecution.created_at >= today,
            AIExecution.created_at < today + timedelta(days=1),
            AIExecution.model != "demo",
        ).count()
        if used >= settings.ai_daily_limit:
            raise HTTPException(429, "Límite diario de generaciones alcanzado. Se renueva a las 00:00 UTC.")
    execution = AIExecution(
        need_id=need_id,
        prompt_version=prompt_version(db, agent),
        agent_type=agent,
        model=settings.ai_model if settings.uses_live_provider else "demo",
        temperature=0.2 if settings.uses_live_provider else None,
        input_json=payload,
        status="RUNNING",
        execution_time_ms=0,
    )
    db.add(execution)
    db.flush()
    execution_id = execution.id
    # No mantener una transacción abierta mientras responde el proveedor.
    db.commit()
    return execution_id


def generation_failure(
    db: Session, execution_id: int, exc: Exception, result: Generation | None
) -> HTTPException:
    db.rollback()
    detail = "No se pudo completar la generación."
    error = type(exc).__name__
    status_code = status.HTTP_502_BAD_GATEWAY
    if isinstance(exc, ValidationError):
        detail = "El agente produjo una respuesta con campos inválidos."
        error = str(exc.errors(include_input=False, include_context=False, include_url=False))
    elif isinstance(exc, httpx.HTTPStatusError):
        detail = error = provider_message(exc.response)
        if exc.response.status_code == 429 or exc.response.is_server_error:
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    elif isinstance(exc, httpx.TimeoutException):
        detail = "Se agotó el tiempo de espera de la API de IA."
        status_code = status.HTTP_504_GATEWAY_TIMEOUT
    elif isinstance(exc, httpx.RequestError):
        detail = "No se pudo establecer la conexión con la API de IA."
    elif isinstance(exc, UnknownAcceptanceCriteria):
        detail = "El agente de pruebas hizo referencia a criterios inexistentes."
        error = str(exc)
    elif isinstance(exc, HTTPException):
        error = str(exc.detail)

    execution = db.get(AIExecution, execution_id)
    if execution:
        if result is not None:
            record_generation(execution, result, result.output)
        execution.status = "FAILURE"
        execution.execution_time_ms = round((utc_now() - execution.created_at).total_seconds() * 1000)
        execution.error_message = error[:2000]
        db.commit()
    if isinstance(exc, HTTPException):
        return exc
    return HTTPException(status_code, detail)


def record_generation(execution: AIExecution, result: Generation, output: dict) -> None:
    execution.model = result.model
    execution.output_json = output
    execution.execution_time_ms = result.elapsed_ms
    execution.input_tokens = result.input_tokens
    execution.output_tokens = result.output_tokens


@router.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(data: ProjectIn, db: Session = Depends(get_db)):
    project = Project(**data.model_dump())
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db)):
    return db.query(Project).order_by(Project.id.desc()).all()


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: int, db: Session = Depends(get_db)):
    return project_or_404(db, project_id)


@router.post(
    "/projects/{project_id}/needs",
    response_model=NeedOut,
    status_code=status.HTTP_201_CREATED,
)
def create_need(project_id: int, data: NeedIn, db: Session = Depends(get_db)):
    project_or_404(db, project_id)
    need = Need(project_id=project_id, **data.model_dump())
    db.add(need)
    db.commit()
    db.refresh(need)
    return need


@router.get("/projects/{project_id}/needs", response_model=list[NeedOut])
def list_needs(project_id: int, db: Session = Depends(get_db)):
    project_or_404(db, project_id)
    return db.query(Need).filter_by(project_id=project_id).order_by(Need.id).all()


@router.get("/projects/{project_id}/requirements")
def list_requirements(project_id: int, db: Session = Depends(get_db)):
    project = project_or_404(db, project_id)
    return [
        requirement_payload(requirement)
        for need in project.needs
        for requirement in need.requirements
    ]


@router.post("/needs/{need_id}/generate-requirements")
def generate_requirements(need_id: int, db: Session = Depends(get_db)):
    need = db.get(Need, need_id)
    if not need:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Necesidad no encontrada")
    if need.requirements:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "La necesidad ya tiene requisitos generados",
        )

    input_payload = {"description": need.description}
    execution_id = start_execution(db, "REQUIREMENTS", need.id, input_payload)
    result = None
    try:
        result = llm.generate("REQUIREMENTS", input_payload)
        output = RequirementsGeneration.model_validate(result.output)
        need = db.get(Need, need_id, with_for_update=True, populate_existing=True)
        if need.requirements:
            raise HTTPException(409, "La necesidad ya tiene requisitos generados")
        execution = db.get(AIExecution, execution_id)
        record_generation(execution, result, output.model_dump())
        execution.status = "SUCCESS"
        for row in output.requirements:
            requirement = Requirement(
                need_id=need.id,
                ai_execution_id=execution_id,
                code=row.code,
                type=row.type,
                title=row.title,
                description=row.description,
                priority=row.priority,
            )
            requirement.acceptance_criteria = [
                AcceptanceCriteria(code=item.code, description=item.description)
                for item in row.acceptance_criteria
            ]
            db.add(requirement)
        db.commit()
    except Exception as exc:
        raise generation_failure(db, execution_id, exc, result)

    return {
        "count": len(output.requirements),
        "execution_id": execution_id,
        "execution_ms": result.elapsed_ms,
        "model": result.model,
        "ambiguities": output.ambiguities,
        "missing_information": output.missing_information,
    }


@router.put("/requirements/{requirement_id}")
def update_requirement(
    requirement_id: int,
    data: RequirementEdit,
    db: Session = Depends(get_db),
    token: ReviewerToken = None,
):
    verify_reviewer(data, token)
    requirement = requirement_or_404(db, requirement_id, lock=True)
    if requirement.tests:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No se puede editar un requisito que ya tiene casos de prueba",
        )
    original = requirement_payload(requirement)
    fields = data.model_dump(exclude={"acceptance_criteria", "reviewer", "reason"})
    for field, value in fields.items():
        setattr(requirement, field, value)
    requirement.acceptance_criteria.clear()
    db.flush()
    requirement.acceptance_criteria = [
        AcceptanceCriteria(code=item.code, description=item.description)
        for item in data.acceptance_criteria
    ]
    requirement.status = "IN_REVIEW"
    db.flush()
    updated = requirement_payload(requirement)
    db.add(
        HumanReview(
            requirement=requirement,
            reviewer=data.reviewer,
            action="EDIT",
            original_value=original,
            new_value=updated,
            reason=data.reason,
        )
    )
    db.commit()
    return updated


@router.post("/requirements/{requirement_id}/decision/{action}")
def decide_requirement(
    requirement_id: int,
    action: str,
    decision: ReviewDecision | None = None,
    db: Session = Depends(get_db),
    token: ReviewerToken = None,
):
    decision = decision or ReviewDecision()
    verify_reviewer(decision, token)
    requirement = requirement_or_404(db, requirement_id, lock=True)
    if action == "reject" and requirement.tests:
        raise HTTPException(409, "No se puede rechazar un requisito con casos asociados")
    if action not in {"approve", "reject"}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Acción no válida")
    original = requirement_payload(requirement)
    requirement.status = "APPROVED" if action == "approve" else "REJECTED"
    db.flush()
    db.add(
        HumanReview(
            requirement=requirement,
            reviewer=decision.reviewer,
            action=requirement.status,
            original_value=original,
            new_value=requirement_payload(requirement),
            reason=decision.reason,
        )
    )
    db.commit()
    return {"id": requirement_id, "status": requirement.status}


@router.post("/requirements/{requirement_id}/approve", include_in_schema=False)
def approve_requirement(requirement_id: int, db: Session = Depends(get_db), token: ReviewerToken = None):
    return decide_requirement(requirement_id, "approve", None, db, token)


@router.post("/requirements/{requirement_id}/reject", include_in_schema=False)
def reject_requirement(requirement_id: int, db: Session = Depends(get_db), token: ReviewerToken = None):
    return decide_requirement(requirement_id, "reject", None, db, token)


def testing_payload(db: Session, target: Requirement) -> dict:
    """Las reglas compartidas aportan contexto. Solo el requisito objetivo aporta enlaces."""
    payload = {
        "requirement": {
            "code": target.code,
            "title": target.title,
            "description": target.description,
            "acceptance_criteria": [
                {"code": item.code, "description": item.description}
                for item in sorted(target.acceptance_criteria, key=lambda row: row.id)
            ],
        }
    }
    others = (
        db.query(Requirement)
        .filter_by(need_id=target.need_id, status="APPROVED")
        .filter(Requirement.id != target.id)
        .order_by(Requirement.id)
        .all()
    )
    if others:
        payload["approved_context"] = [
            {
                "description": row.description,
                "criteria": [item.description for item in sorted(row.acceptance_criteria, key=lambda c: c.id)],
            }
            for row in others
        ]
    return payload


def build_test_cases(
    requirement: Requirement, execution_id: int, output: TestsGeneration
) -> list[TestCase]:
    """Construye un lote completo y comprueba sus enlaces antes de persistirlo."""
    criteria_by_code = {item.code: item for item in requirement.acceptance_criteria}
    linked = {code for row in output.test_cases for code in row.acceptance_criteria_codes}
    unknown_codes = linked - criteria_by_code.keys()
    if unknown_codes:
        raise UnknownAcceptanceCriteria(
            "Criterios de aceptación desconocidos: " + ", ".join(sorted(unknown_codes))
        )
    cases = []
    for row in output.test_cases:
        test = TestCase(
            requirement_id=requirement.id,
            ai_execution_id=execution_id,
            code=row.code,
            title=row.title,
            type=row.type,
            preconditions=row.preconditions,
            test_data=row.test_data,
            expected_result=row.expected_result,
        )
        test.steps = [
            TestCaseStep(step_order=index, description=step)
            for index, step in enumerate(row.steps, 1)
        ]
        test.acceptance_criteria = [
            criteria_by_code[code] for code in row.acceptance_criteria_codes
        ]
        cases.append(test)
    return cases


@router.post("/requirements/{requirement_id}/generate-tests")
def generate_tests(requirement_id: int, db: Session = Depends(get_db)):
    requirement = requirement_or_404(db, requirement_id)
    if requirement.status != "APPROVED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Solo se pueden generar pruebas para requisitos aprobados",
        )
    if requirement.tests:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "El requisito ya tiene casos de prueba generados",
        )

    snapshot = requirement_payload(requirement)
    need_id = requirement.need_id
    input_payload = testing_payload(db, requirement)
    execution_id = start_execution(db, "TESTING", need_id, input_payload)
    result = None
    try:
        result = llm.generate("TESTING", input_payload)
        output = TestsGeneration.model_validate(result.output)
        # Bloquear en orden estable al comprobar si cambió algún requisito del contexto.
        related = (
            db.query(Requirement)
            .filter_by(need_id=need_id)
            .order_by(Requirement.id)
            .populate_existing()
            .with_for_update()
            .all()
        )
        requirement = next((item for item in related if item.id == requirement_id), None)
        if requirement is None:
            raise HTTPException(409, "El requisito ya no está disponible")
        if requirement.status != "APPROVED" or requirement_payload(requirement) != snapshot:
            raise HTTPException(409, "El requisito cambió durante la generación")
        if testing_payload(db, requirement) != input_payload:
            raise HTTPException(409, "Las reglas aprobadas cambiaron durante la generación")
        if requirement.tests:
            raise HTTPException(409, "El requisito ya tiene casos de prueba generados")
        execution = db.get(AIExecution, execution_id)
        record_generation(execution, result, output.model_dump())
        execution.status = "SUCCESS"
        db.add_all(build_test_cases(requirement, execution_id, output))
        db.commit()
    except Exception as exc:
        raise generation_failure(db, execution_id, exc, result)

    return {
        "count": len(output.test_cases),
        "execution_id": execution_id,
        "execution_ms": result.elapsed_ms,
        "model": result.model,
    }


@router.get("/requirements/{requirement_id}/tests")
def list_tests(requirement_id: int, db: Session = Depends(get_db)):
    requirement_or_404(db, requirement_id)
    tests = db.query(TestCase).filter_by(requirement_id=requirement_id).order_by(TestCase.id)
    return [test_payload(test) for test in tests]


@router.post("/tests/{test_id}/decision/{action}")
def decide_test(
    test_id: int,
    action: str,
    decision: ReviewDecision | None = None,
    db: Session = Depends(get_db),
    token: ReviewerToken = None,
):
    decision = decision or ReviewDecision()
    verify_reviewer(decision, token)
    test = db.get(TestCase, test_id, with_for_update=True)
    if not test:
        raise HTTPException(404, "Caso de prueba no encontrado")
    if action not in {"approve", "reject"}:
        raise HTTPException(404, "Acción no válida")
    original = test_payload(test)
    test.status = "APPROVED" if action == "approve" else "REJECTED"
    db.add(HumanReview(
        test_case=test,
        reviewer=decision.reviewer,
        action=test.status,
        original_value=original,
        new_value=test_payload(test),
        reason=decision.reason,
    ))
    db.commit()
    return {"id": test_id, "status": test.status}


@router.get("/projects/{project_id}/traceability")
def traceability(project_id: int, db: Session = Depends(get_db)):
    project = project_or_404(db, project_id)
    return [
        {
            "need_id": need.id,
            "need": need.description,
            "requirements": [
                {
                    "id": requirement.id,
                    "code": requirement.code,
                    "title": requirement.title,
                    "status": requirement.status,
                    "acceptance_criteria": [
                        {
                            "code": criterion.code,
                            "description": criterion.description,
                        }
                        for criterion in requirement.acceptance_criteria
                    ],
                    "tests": [
                        {
                            "id": test.id,
                            "code": test.code,
                            "title": test.title,
                            "type": test.type,
                            "status": test.status,
                            "acceptance_criteria_codes": [
                                criterion.code
                                for criterion in test.acceptance_criteria
                            ],
                        }
                        for test in requirement.tests
                    ],
                }
                for requirement in need.requirements
            ],
        }
        for need in project.needs
    ]


@router.get("/projects/{project_id}/metrics")
def metrics(project_id: int, db: Session = Depends(get_db)):
    project = project_or_404(db, project_id)
    requirements = [item for need in project.needs for item in need.requirements]
    tests = [test for requirement in requirements for test in requirement.tests]
    executions = project_executions(db, project_id)
    successful = [item for item in executions if item.status == "SUCCESS"]
    criteria = [
        criterion
        for requirement in requirements
        for criterion in requirement.acceptance_criteria
    ]
    approved = [item for item in requirements if item.status == "APPROVED"]
    complete = [
        item
        for item in requirements
        if item.title.strip()
        and item.description.strip()
        and item.acceptance_criteria
    ]
    traced = [item for item in approved if item.tests]
    covered_criteria = [criterion for criterion in criteria if criterion.tests]
    valid_tests = [test for test in tests if test.requirement.status == "APPROVED"]

    def percentage(part: int, total: int) -> float | None:
        return round((part / total) * 100, 2) if total else None

    average_time = (
        round(sum(item.execution_time_ms for item in successful) / len(successful), 2)
        if successful
        else None
    )
    return {
        "needs": len(project.needs),
        "requirements": len(requirements),
        "approved_requirements": len(approved),
        "traced_requirements": len(traced),
        "complete_requirements": len(complete),
        "acceptance_criteria": len(criteria),
        "covered_acceptance_criteria": len(covered_criteria),
        "test_cases": len(tests),
        "pending_test_cases": sum(t.status in {"GENERATED", "IN_REVIEW"} for t in tests),
        "approved_test_cases": sum(t.status == "APPROVED" for t in tests),
        "rejected_test_cases": sum(t.status == "REJECTED" for t in tests),
        "valid_test_links": len(valid_tests),
        "ai_executions": len(successful),
        "ai_failed_executions": sum(item.status == "FAILURE" for item in executions),
        "quality_indicators": {
            "average_generation_time_ms": average_time,
            "requirements_completeness_pct": percentage(
                len(complete), len(requirements)
            ),
            "requirement_traceability_pct": percentage(len(traced), len(approved)),
            "traceability_integrity_pct": percentage(len(valid_tests), len(tests)),
            "acceptance_criteria_coverage_pct": percentage(
                len(covered_criteria), len(criteria)
            ),
        },
        "targets": {
            "time_reduction_pct": 25.0,
            "requirements_completeness_pct": 90.0,
            "requirement_traceability_pct": 95.0,
            "traceability_integrity_pct": 100.0,
            "acceptance_criteria_coverage_pct": 95.0,
            "time_reduction_requires_manual_baseline": True,
        },
    }


def project_executions(db: Session, project_id: int) -> list[AIExecution]:
    return (
        db.query(AIExecution)
        .join(Need, AIExecution.need_id == Need.id)
        .filter(Need.project_id == project_id)
        .order_by(AIExecution.id)
        .all()
    )


@router.get("/projects/{project_id}/evidence", response_class=JSONResponse)
def export_evidence(project_id: int, db: Session = Depends(get_db)):
    project = project_or_404(db, project_id)
    needs = sorted(project.needs, key=lambda item: item.id)
    requirements = sorted(
        (item for need in needs for item in need.requirements), key=lambda item: item.id
    )
    tests = sorted(
        (item for requirement in requirements for item in requirement.tests),
        key=lambda item: item.id,
    )
    artifacts = [*requirements, *tests]
    current_execution_ids = {item.ai_execution_id for item in artifacts}
    reviews = sorted((review for item in artifacts for review in item.reviews), key=lambda item: item.id)
    executions = project_executions(db, project_id)

    data = {
        "schema_version": 1,
        "exported_at": utc_now().replace(tzinfo=timezone.utc),
        "project": ProjectOut.model_validate(project),
        "needs": [NeedOut.model_validate(need) for need in needs],
        "requirements": [
            {**requirement_payload(item), "execution_id": item.ai_execution_id}
            for item in requirements
        ],
        "test_cases": [
            {**test_payload(item), "execution_id": item.ai_execution_id}
            for item in tests
        ],
        "reviews": [
            {
                "id": item.id,
                "requirement_id": item.requirement_id,
                "test_case_id": item.test_case_id,
                "reviewer": item.reviewer,
                "action": item.action,
                "reason": item.reason,
                "original_value": item.original_value,
                "new_value": item.new_value,
                "created_at": item.created_at.replace(tzinfo=timezone.utc),
            }
            for item in reviews
        ],
        "executions": [
            {
                "id": item.id,
                "need_id": item.need_id,
                "agent_type": item.agent_type,
                "has_current_artifacts": item.id in current_execution_ids,
                "model": item.model,
                "prompt_version": item.prompt_version.version if item.prompt_version else None,
                "temperature": item.temperature,
                "execution_time_ms": item.execution_time_ms,
                "input_tokens": item.input_tokens,
                "output_tokens": item.output_tokens,
                "status": item.status,
                "error_message": item.error_message,
                "created_at": item.created_at.replace(tzinfo=timezone.utc),
                "input": item.input_json,
                "output": item.output_json,
            }
            for item in executions
        ],
        "traceability": traceability(project_id, db),
        "metrics": metrics(project_id, db),
    }
    return JSONResponse(
        jsonable_encoder(data),
        headers={
            "Content-Disposition": f'attachment; filename="sdlc-ai-proyecto-{project_id}.json"',
            "Cache-Control": "no-store",
        },
    )
