import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app import api as api_module
from app.db import Base, SessionLocal, engine
from app.main import app
from app.llm import Generation
from app.models import AIExecution, HumanReview


client = TestClient(app)


def setup_function():
    if engine.dialect.name == "postgresql":
        assert engine.url.database == "sdlc_test"
        tables = ", ".join(engine.dialect.identifier_preparer.quote(t.name) for t in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.exec_driver_sql(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
        return
    assert engine.dialect.name == "sqlite" and Path(engine.url.database).name == "test.db"
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def test_complete_mvp_flow_and_guards():
    project = client.post(
        "/api/projects",
        json={"name": "Portal", "description": "Caso de estudio"},
    )
    assert project.status_code == 201
    project_id = project.json()["id"]

    invalid_need = client.post(
        f"/api/projects/{project_id}/needs",
        json={"description": "corta"},
    )
    assert invalid_need.status_code == 422

    need = client.post(
        f"/api/projects/{project_id}/needs",
        json={"description": "Como cliente quiero recuperar mi contraseña por correo."},
    )
    assert need.status_code == 201
    need_id = need.json()["id"]

    generated = client.post(f"/api/needs/{need_id}/generate-requirements")
    assert generated.status_code == 200
    assert generated.json()["count"] == 1
    assert generated.json()["model"] == "demo"

    duplicate = client.post(f"/api/needs/{need_id}/generate-requirements")
    assert duplicate.status_code == 409

    requirements = client.get(f"/api/projects/{project_id}/requirements").json()
    requirement_id = requirements[0]["id"]
    assert requirements[0]["status"] == "GENERATED"
    assert requirements[0]["acceptance_criteria"]

    updated = client.put(
        f"/api/requirements/{requirement_id}",
        json={
            "type": "functional",
            "title": "Recuperar contraseña por correo",
            "description": "El portal permitirá solicitar un enlace de recuperación por correo.",
            "priority": "high",
            "acceptance_criteria": [
                {
                    "code": "AC-001",
                    "description": "Se informa que la solicitud fue recibida.",
                },
                {
                    "code": "AC-002",
                    "description": "El enlace solo puede utilizarse una vez.",
                },
            ],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "IN_REVIEW"
    assert {item["code"] for item in updated.json()["acceptance_criteria"]} == {
        "AC-001",
        "AC-002",
    }

    blocked = client.post(f"/api/requirements/{requirement_id}/generate-tests")
    assert blocked.status_code == 409

    approved = client.post(
        f"/api/requirements/{requirement_id}/decision/approve",
        json={"reviewer": "analista", "reason": "Verificado"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"

    tests = client.post(f"/api/requirements/{requirement_id}/generate-tests")
    assert tests.status_code == 200
    assert tests.json()["count"] == 2

    listed_tests = client.get(f"/api/requirements/{requirement_id}/tests")
    assert listed_tests.status_code == 200
    assert all(
        set(item["acceptance_criteria_codes"]) == {"AC-001", "AC-002"}
        for item in listed_tests.json()
    )

    duplicate_tests = client.post(f"/api/requirements/{requirement_id}/generate-tests")
    assert duplicate_tests.status_code == 409

    traceability = client.get(f"/api/projects/{project_id}/traceability")
    assert traceability.status_code == 200
    assert len(traceability.json()[0]["requirements"][0]["tests"]) == 2
    assert len(traceability.json()[0]["requirements"][0]["acceptance_criteria"]) == 2

    blocked_edit = client.put(
        f"/api/requirements/{requirement_id}",
        json={
            "type": "functional",
            "title": "Cambio tardío",
            "description": "No debe modificarse después de generar las pruebas.",
            "priority": "high",
            "acceptance_criteria": [
                {"code": "AC-001", "description": "Criterio tardío inválido."}
            ],
        },
    )
    assert blocked_edit.status_code == 409

    metrics = client.get(f"/api/projects/{project_id}/metrics")
    assert metrics.status_code == 200
    data = metrics.json()
    assert data["needs"] == 1
    assert data["requirements"] == 1
    assert data["approved_requirements"] == 1
    assert data["test_cases"] == 2
    assert data["pending_test_cases"] == 2
    assert data["approved_test_cases"] == data["rejected_test_cases"] == 0
    assert data["traced_requirements"] == data["complete_requirements"] == 1
    assert data["acceptance_criteria"] == data["covered_acceptance_criteria"] == 2
    assert data["valid_test_links"] == 2
    assert data["ai_executions"] == 2
    assert data["quality_indicators"]["requirements_completeness_pct"] == 100.0
    assert data["quality_indicators"]["requirement_traceability_pct"] == 100.0
    assert data["quality_indicators"]["acceptance_criteria_coverage_pct"] == 100.0
    assert data["targets"]["time_reduction_pct"] == 25.0

    with SessionLocal() as db:
        assert db.query(HumanReview).count() == 2


def test_evidence_keeps_initial_artifacts_and_scopes_review_history_to_project():
    fixture = Path(__file__).resolve().parents[1] / "app" / "static" / "scenario.json"
    description = json.loads(fixture.read_text(encoding="utf-8"))["description"]
    project = client.post("/api/projects", json={"name": "Caso de estudio"}).json()
    other = client.post("/api/projects", json={"name": "Proyecto de control"}).json()

    for item in (project, other):
        need = client.post(
            f"/api/projects/{item['id']}/needs", json={"description": description}
        ).json()
        assert client.post(f"/api/needs/{need['id']}/generate-requirements").status_code == 200

    project_path = f"/api/projects/{project['id']}"
    requirements = client.get(f"{project_path}/requirements").json()
    first = requirements[0]
    first_path = f"/api/requirements/{first['id']}"
    changed_title = "Solicitud de recuperación por correo"
    edited = client.put(first_path, json={
        **first, "title": changed_title, "reviewer": "REV-01", "reason": "Precisión del título"
    })
    assert edited.status_code == 200
    assert client.post(
        f"{first_path}/decision/approve", json={"reviewer": "REV-01"}
    ).status_code == 200
    assert client.post(f"{first_path}/generate-tests").status_code == 200
    test = client.get(f"{first_path}/tests").json()[0]
    assert client.post(
        f"/api/tests/{test['id']}/decision/reject",
        json={"reviewer": "REV-02", "reason": "Revisión de prueba"},
    ).status_code == 200

    response = client.get(f"{project_path}/evidence")
    assert response.status_code == 200
    assert response.headers["content-disposition"] == (
        f'attachment; filename="sdlc-ai-proyecto-{project["id"]}.json"'
    )
    data = response.json()
    assert data["schema_version"] == 1
    assert data["project"]["id"] == project["id"]
    assert len(data["needs"]) == 1
    assert {item["id"] for item in data["requirements"]} == {item["id"] for item in requirements}
    assert data["requirements"][0]["title"] == changed_title
    assert len(data["executions"]) == 2
    assert all(row["has_current_artifacts"] for row in data["executions"])
    assert data["executions"][0]["output"]["requirements"][0]["title"] == first["title"]
    assert [item["prompt_version"] for item in data["executions"]] == [
        "requirements_v1.0", "testing_v1.3"
    ]
    assert [item["reviewer"] for item in data["reviews"]] == ["REV-01", "REV-01", "REV-02"]
    assert data["reviews"][0]["reason"] == "Precisión del título"
    assert data["reviews"][1]["original_value"]["status"] == "IN_REVIEW"
    assert data["reviews"][2]["new_value"]["status"] == "REJECTED"
    assert data["traceability"] == client.get(f"{project_path}/traceability").json()
    assert client.get("/api/projects/9999/evidence").status_code == 404


def test_reject_requirement_records_decision():
    project_id = client.post("/api/projects", json={"name": "Portal"}).json()["id"]
    need_id = client.post(
        f"/api/projects/{project_id}/needs",
        json={"description": "Como cliente quiero recuperar el acceso al portal."},
    ).json()["id"]
    client.post(f"/api/needs/{need_id}/generate-requirements")
    requirement_id = client.get(
        f"/api/projects/{project_id}/requirements"
    ).json()[0]["id"]

    rejected = client.post(
        f"/api/requirements/{requirement_id}/decision/reject",
        json={"reviewer": "analista", "reason": "Falta una regla de seguridad"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"
    assert client.post(
        f"/api/requirements/{requirement_id}/generate-tests"
    ).status_code == 409

    with SessionLocal() as db:
        review = db.query(HumanReview).one()
        assert review.action == "REJECTED"
        assert review.reason == "Falta una regla de seguridad"


def test_unknown_acceptance_criterion_fails_without_partial_tests(monkeypatch):
    project_id = client.post("/api/projects", json={"name": "Portal"}).json()["id"]
    need_id = client.post(
        f"/api/projects/{project_id}/needs",
        json={"description": "Como cliente quiero recuperar el acceso al portal."},
    ).json()["id"]
    client.post(f"/api/needs/{need_id}/generate-requirements")
    requirement_id = client.get(
        f"/api/projects/{project_id}/requirements"
    ).json()[0]["id"]
    client.post(f"/api/requirements/{requirement_id}/decision/approve")

    def invalid_testing_output(agent, payload):
        assert agent == "TESTING"
        return Generation(
            {
                "test_cases": [
                    {
                        "code": "TC-INVALID",
                        "title": "Caso con criterio inexistente",
                        "type": "negative",
                        "preconditions": [],
                        "steps": ["Ejecutar el flujo"],
                        "expected_result": "El sistema rechaza la operación.",
                        "acceptance_criteria_codes": ["AC-NO-EXISTE"],
                    }
                ]
            },
            1,
            "demo",
        )

    monkeypatch.setattr(api_module.llm, "generate", invalid_testing_output)
    response = client.post(f"/api/requirements/{requirement_id}/generate-tests")
    assert response.status_code == 502
    assert client.get(f"/api/requirements/{requirement_id}/tests").json() == []

    with SessionLocal() as db:
        execution = (
            db.query(AIExecution)
            .filter_by(agent_type="TESTING")
            .order_by(AIExecution.id.desc())
            .first()
        )
        assert execution.status == "FAILURE"
        assert "AC-NO-EXISTE" in execution.error_message

    evidence = client.get(f"/api/projects/{project_id}/evidence").json()
    recorded = evidence["executions"][-1]
    assert recorded["need_id"] == need_id
    assert recorded["status"] == "FAILURE"
    assert "AC-NO-EXISTE" in recorded["error_message"]
    assert recorded["output"]["test_cases"][0]["code"] == "TC-INVALID"
    assert evidence["test_cases"] == []


def accepted_requirement():
    project_id = client.post("/api/projects", json={"name": "Portal"}).json()["id"]
    need_id = client.post(
        f"/api/projects/{project_id}/needs",
        json={"description": "Como cliente quiero recuperar el acceso al portal."},
    ).json()["id"]
    assert client.post(f"/api/needs/{need_id}/generate-requirements").status_code == 200
    requirement = client.get(f"/api/projects/{project_id}/requirements").json()[0]
    assert client.post(f"/api/requirements/{requirement['id']}/approve").status_code == 200
    return project_id, requirement["id"]


def test_portal_example_links_positive_negative_and_boundary_cases():
    from app.demo import SCENARIO

    project_id = client.post("/api/projects", json={"name": "Caso sintético"}).json()["id"]
    need = client.post(
        f"/api/projects/{project_id}/needs",
        json={"description": SCENARIO["description"]},
    ).json()
    result = client.post(f"/api/needs/{need['id']}/generate-requirements")
    assert result.json()["count"] == 2
    requirements = client.get(f"/api/projects/{project_id}/requirements").json()
    all_cases = []
    for requirement in requirements:
        url = f"/api/requirements/{requirement['id']}"
        assert client.post(f"{url}/approve").status_code == 200
        assert client.post(f"{url}/generate-tests").status_code == 200
        cases = client.get(f"{url}/tests").json()
        assert all(test["test_data"] for test in cases)
        assert {code for test in cases for code in test["acceptance_criteria_codes"]} == {
            item["code"] for item in requirement["acceptance_criteria"]
        }
        all_cases.extend(cases)
    assert len(all_cases) == 6
    assert {test["type"] for test in all_cases} == {"positive", "negative", "boundary"}
    assert {test["test_data"][0] for test in all_cases if test["type"] == "boundary"} == {
        "Antigüedad del enlace: 29 min 59 s.", "Antigüedad del enlace: 30 min 00 s."
    }

    metrics = client.get(f"/api/projects/{project_id}/metrics").json()
    assert metrics["test_cases"] == 6
    assert metrics["quality_indicators"]["traceability_integrity_pct"] == 100.0


def test_review_case_updates_matrix_and_keeps_audit():
    project_id, requirement_id = accepted_requirement()
    url = f"/api/requirements/{requirement_id}"
    assert client.post(f"{url}/generate-tests").status_code == 200
    test_id = client.get(f"{url}/tests").json()[0]["id"]
    assert client.post(f"/api/tests/{test_id}/decision/approve").json()["status"] == "APPROVED"
    trace = client.get(f"/api/projects/{project_id}/traceability").json()
    assert trace[0]["requirements"][0]["tests"][0]["status"] == "APPROVED"
    metrics = client.get(f"/api/projects/{project_id}/metrics").json()
    assert metrics["approved_test_cases"] == 1
    assert metrics["pending_test_cases"] == 1
    assert client.post(f"/api/tests/{test_id}/decision/reject", json={
        "reason": "Aclarar los datos de prueba"
    }).status_code == 200
    metrics = client.get(f"/api/projects/{project_id}/metrics").json()
    assert metrics["rejected_test_cases"] == 1
    assert metrics["approved_test_cases"] == 0
    assert metrics["pending_test_cases"] == 1
    with SessionLocal() as db:
        review = db.query(HumanReview).filter_by(test_case_id=test_id, action="REJECTED").one()
        assert review.original_value["status"] == "APPROVED"
        assert review.new_value["status"] == "REJECTED"
        assert review.reason == "Aclarar los datos de prueba"


def test_rejecting_requirement_with_cases_preserves_integrity():
    project_id, requirement_id = accepted_requirement()
    url = f"/api/requirements/{requirement_id}"
    assert client.post(f"{url}/generate-tests").status_code == 200
    assert client.post(f"{url}/reject").status_code == 409
    metrics = client.get(f"/api/projects/{project_id}/metrics").json()
    assert metrics["quality_indicators"]["traceability_integrity_pct"] == 100.0


def test_removal_of_approval_during_generation_does_not_save_cases(monkeypatch):
    _, requirement_id = accepted_requirement()
    url = f"/api/requirements/{requirement_id}"
    generate = api_module.llm.generate

    def concurrent_rejection(agent, payload):
        assert client.post(f"{url}/reject").status_code == 200
        return generate(agent, payload)

    monkeypatch.setattr(api_module.llm, "generate", concurrent_rejection)
    assert client.post(f"{url}/generate-tests").status_code == 409
    assert client.get(f"{url}/tests").json() == []


def test_invalid_generated_requirement_criteria_can_be_retried(monkeypatch):
    from copy import deepcopy

    project_id = client.post("/api/projects", json={"name": "Portal"}).json()["id"]
    need_id = client.post(
        f"/api/projects/{project_id}/needs",
        json={"description": "El portal debe permitir recuperar el acceso."},
    ).json()["id"]
    endpoint = f"/api/needs/{need_id}/generate-requirements"
    generate = api_module.llm.generate

    def duplicate_criteria(agent, payload):
        result = generate(agent, payload)
        invalid = deepcopy(result.output)
        invalid["requirements"][0]["acceptance_criteria"] *= 2
        return Generation(invalid, result.elapsed_ms, result.model, 41, 12)

    with monkeypatch.context() as patch:
        patch.setattr(api_module.llm, "generate", duplicate_criteria)
        assert client.post(endpoint).status_code == 502
    assert client.get(f"/api/projects/{project_id}/requirements").json() == []
    failed = client.get(f"/api/projects/{project_id}/evidence").json()["executions"]
    assert [(item["need_id"], item["status"]) for item in failed] == [(need_id, "FAILURE")]
    assert failed[0]["input_tokens"] == 41
    assert failed[0]["output_tokens"] == 12
    assert client.post(endpoint).status_code == 200

    other_id = client.post("/api/projects", json={"name": "Control"}).json()["id"]
    other_need = client.post(
        f"/api/projects/{other_id}/needs",
        json={"description": "El portal debe permitir recuperar el acceso."},
    ).json()["id"]
    assert client.post(f"/api/needs/{other_need}/generate-requirements").status_code == 200

    evidence = client.get(f"/api/projects/{project_id}/evidence").json()
    attempts = evidence["executions"]
    assert [(item["need_id"], item["status"]) for item in attempts] == [
        (need_id, "FAILURE"),
        (need_id, "SUCCESS"),
    ]
    assert evidence["requirements"][0]["execution_id"] == attempts[1]["id"]
    assert evidence["metrics"]["ai_executions"] == 1
    assert evidence["metrics"]["ai_failed_executions"] == 1
    assert evidence["metrics"]["quality_indicators"]["average_generation_time_ms"] == (
        attempts[1]["execution_time_ms"]
    )
    other = client.get(f"/api/projects/{other_id}/evidence").json()
    assert [(item["need_id"], item["status"]) for item in other["executions"]] == [
        (other_need, "SUCCESS"),
    ]


def test_generated_case_rejects_blank_steps(monkeypatch):
    _, requirement_id = accepted_requirement()
    url = f"/api/requirements/{requirement_id}"
    generate = api_module.llm.generate

    def blank_step(agent, payload):
        result = generate(agent, payload)
        result.output["test_cases"][-1]["steps"] = ["   "]
        return result

    monkeypatch.setattr(api_module.llm, "generate", blank_step)
    assert client.post(f"{url}/generate-tests").status_code == 502
    assert client.get(f"{url}/tests").json() == []


def test_interface_and_scenario_are_served_by_fastapi(monkeypatch):
    page = client.get("/")
    assert page.status_code == 200
    assert "Trazabilidad de requisitos" in page.text
    assert 'id="provider-status"' in page.text
    assert 'id="example"' not in page.text and 'id="example-scenario"' not in page.text
    assert 'id="reviewer"' in page.text and 'id="reason"' in page.text
    assert "reviewer-token" not in page.text
    assert 'id="requirements-loading" role="status" hidden' in page.text
    assert 'id="generate" type="button"' in page.text
    assert client.get("/api/runtime").json() == {"mode": "demo", "configured_model": None}
    with monkeypatch.context() as patch:
        patch.setattr(api_module.settings, "ai_mode", "live")
        patch.setattr(api_module.settings, "ai_api_key", "token-de-prueba")
        assert client.get("/api/runtime").json() == {
            "mode": "live", "configured_model": api_module.settings.ai_model
        }
    assert client.get("/demo/app.js").status_code == 200
    assert client.get("/demo/style.css").status_code == 200
    scenario = client.get("/demo/scenario.json").json()
    assert "30 minutos" in scenario["description"]


def test_second_scenario_covers_distinct_booking_rules():
    scenario = client.get("/demo/scenario-reservas.json").json()
    project = client.post("/api/projects", json={"name": "Biblioteca"}).json()
    path = f"/api/projects/{project['id']}"
    need = client.post(f"{path}/needs", json={"description": scenario["description"]}).json()
    assert client.post(f"/api/needs/{need['id']}/generate-requirements").json()["count"] == 3
    for req in client.get(f"{path}/requirements").json():
        req_path = f"/api/requirements/{req['id']}"
        assert client.post(f"{req_path}/approve").status_code == 200
        assert client.post(f"{req_path}/generate-tests").status_code == 200
    data = client.get(f"{path}/evidence").json()
    cases = data["test_cases"]
    assert len(cases) == 8
    assert len({criterion for case in cases for criterion in case["acceptance_criteria_codes"]}) == 7
    assert sum("AC-007" in case["acceptance_criteria_codes"] for case in cases) == 2


def test_configured_reviewer_credential_is_checked_and_not_exported(monkeypatch):
    from pydantic import SecretStr

    project_id, requirement_id = accepted_requirement()
    token = "credencial-local-de-prueba"
    monkeypatch.setattr(api_module.settings, "reviewer_tokens", {"REV-01": SecretStr(token)})
    path = f"/api/requirements/{requirement_id}/decision/reject"
    assert client.post(path, json={"reviewer": "REV-01"}).status_code == 401
    assert client.post(path, json={"reviewer": "REV-02"}, headers={"X-SDLC-Reviewer-Token": token}).status_code == 401
    response = client.post(path, json={"reviewer": "REV-01"}, headers={"X-SDLC-Reviewer-Token": token})
    assert response.status_code == 200
    evidence = client.get(f"/api/projects/{project_id}/evidence")
    assert evidence.json()["reviews"][-1]["reviewer"] == "REV-01"
    assert token not in evidence.text


def test_shared_rules_are_scoped_to_approved_requirements_and_rechecked(monkeypatch):
    scenario = client.get("/demo/scenario-reservas.json").json()
    project_id, _ = accepted_requirement()
    path = f"/api/projects/{project_id}"
    need = client.post(f"{path}/needs", json={"description": scenario["description"]}).json()
    assert client.post(f"/api/needs/{need['id']}/generate-requirements").is_success
    rows = [r for r in client.get(f"{path}/requirements").json() if r["need_id"] == need["id"]]
    rules, target, pending = sorted(rows, key=lambda r: r["code"])
    rules_path = f"/api/requirements/{rules['id']}"
    target_path = f"/api/requirements/{target['id']}"
    assert client.post(f"{rules_path}/approve").is_success
    assert client.post(f"{target_path}/approve").is_success
    generate = api_module.llm.generate

    def changed_during_request(agent, payload):
        assert len(payload["approved_context"]) == 1
        shared = payload["approved_context"][0]
        assert "60 minutos" in shared["description"]
        assert shared["criteria"] == [c["description"] for c in rules["acceptance_criteria"]]
        assert pending["description"] not in str(payload)
        assert client.post(f"{rules_path}/reject").is_success
        return generate(agent, payload)

    with monkeypatch.context() as patch:
        patch.setattr(api_module.llm, "generate", changed_during_request)
        response = client.post(f"{target_path}/generate-tests")
        assert response.status_code == 409
        assert "reglas aprobadas" in response.json()["detail"]
    assert client.get(f"{target_path}/tests").json() == []
    assert client.post(f"{target_path}/generate-tests").is_success
    record = client.get(f"{path}/evidence").json()["executions"][-1]
    assert "approved_context" not in record["input"]


def test_health_and_whitespace_validation():
    assert client.get("/health").json() == {"status": "ok"}
    assert client.post("/api/projects", json={"name": "   "}).status_code == 422
    project = client.post("/api/projects", json={"name": "Vacío"}).json()
    metrics = client.get(f"/api/projects/{project['id']}/metrics").json()
    assert all(value is None for value in metrics["quality_indicators"].values())


def test_only_same_origin_browser_can_modify_local_data():
    data = {"name": "Navegador"}
    assert client.post("/api/projects", json=data, headers={"Origin": "https://example.org"}).status_code == 403
    assert client.get("/api/projects").json() == []
    assert client.post("/api/projects", json=data, headers={"Origin": "http://testserver"}).status_code == 201


def test_provider_quota_failure_then_success_for_both_agents(monkeypatch):
    from app import llm
    from app.demo import demo_requirements, demo_tests

    project = client.post("/api/projects", json={"name": "Integración"}).json()
    path = f"/api/projects/{project['id']}"
    need = client.post(f"{path}/needs", json={"description": "Reservar una sala de estudio."}).json()
    generate = f"/api/needs/{need['id']}/generate-requirements"
    calls = []
    key = "clave-ficticia-privada"

    def provider(request):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == f"Bearer {key}"
        body = json.loads(request.content)
        assert body["store"] is False
        payload = json.loads(body["messages"][1]["content"])
        calls.append(payload)
        if len(calls) in {1, 3}:
            return httpx.Response(429, json={"error": {
                "code": "credit_balance_exhausted", "type": "insufficient_quota", "message": key,
            }})
        output = demo_tests(payload) if "requirement" in payload else demo_requirements(payload)
        return httpx.Response(200, json={
            "model": "modelo-simulado",
            "choices": [{"message": {"content": json.dumps(output)}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 80},
        })

    original = httpx.Client
    monkeypatch.setattr(llm.httpx, "Client", lambda **kwargs: original(
        transport=httpx.MockTransport(provider), **kwargs
    ))
    monkeypatch.setattr(llm.settings, "ai_mode", "live")
    monkeypatch.setattr(llm.settings, "ai_base_url", "https://api.openai.com/v1")
    monkeypatch.setattr(llm.settings, "ai_api_key", key)
    failed = client.post(generate)
    assert failed.status_code == 503
    assert "credit_balance_exhausted" in failed.json()["detail"]
    assert key not in failed.text and len(calls) == 1
    assert client.get(f"{path}/requirements").json() == []
    assert client.post(generate).status_code == 200
    requirement = client.get(f"{path}/requirements").json()[0]
    assert requirement["model"] == "modelo-simulado"
    req_path = f"/api/requirements/{requirement['id']}"
    assert client.post(f"{req_path}/approve").status_code == 422
    assert client.post(f"{req_path}/decision/approve", json={}).status_code == 422
    assert client.post(f"{req_path}/generate-tests").status_code == 409
    assert len(calls) == 2
    assert client.post(f"{req_path}/decision/approve", json={"reviewer": "REV-QA"}).is_success
    assert client.post(f"{req_path}/generate-tests").status_code == 503
    assert len(calls) == 3 and client.get(f"{req_path}/tests").json() == []
    assert client.post(f"{req_path}/generate-tests").is_success
    assert set(calls[-1]) == {"requirement"}
    evidence = client.get(f"{path}/evidence")
    assert key not in evidence.text
    data = evidence.json()
    assert data["test_cases"][0]["model"] == "modelo-simulado"
    assert [e["status"] for e in data["executions"]] == ["FAILURE", "SUCCESS"] * 2
    assert "credit_balance_exhausted" in data["executions"][2]["error_message"]
    assert data["executions"][-1]["output_tokens"] == 80
