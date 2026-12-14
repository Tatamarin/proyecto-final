import json
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .config import settings
from .demo import demo_requirements, demo_tests


PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
PROMPTS = {
    "REQUIREMENTS": ("requirements_v1.0", PROMPTS_DIR / "requirements" / "requirements_v1.0.txt"),
    "TESTING": ("testing_v1.3", PROMPTS_DIR / "testing" / "testing_v1.3.txt"),
}

QUOTA_ERRORS = {
    "credit_balance_exhausted": "Saldo de la API agotado. Recarga la organización de la clave y vuelve a intentarlo.",
    "insufficient_quota": "Cuota de la API insuficiente. Revisa el saldo y los límites de uso.",
    "billing_hard_limit_reached": "Se alcanzó el límite de facturación de la API.",
    "organization_spend_limit_exceeded": "Se alcanzó el límite de gasto de la organización.",
    "project_spend_limit_exceeded": "Se alcanzó el límite de gasto del proyecto de la API.",
    "api_key_spend_limit_exceeded": "Se alcanzó el límite de gasto de la clave de la API.",
    "organization_usage_limit_exceeded": "Se alcanzó el límite de uso de la organización.",
}

@dataclass
class Generation:
    output: dict
    elapsed_ms: int
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


def quota_error(response: httpx.Response) -> str | None:
    if response.status_code != 429:
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        for key in ("code", "type"):
            value = error.get(key)
            if isinstance(value, str) and value in QUOTA_ERRORS:
                return value
    return None


def retryable(response: httpx.Response) -> bool:
    return response.is_server_error or (response.status_code == 429 and not quota_error(response))


def provider_message(response: httpx.Response) -> str:
    """Solo expone diagnósticos conocidos, sin copiar respuestas ni credenciales."""
    code = quota_error(response)
    if code:
        return f"{QUOTA_ERRORS[code]} (HTTP 429 · {code})"
    messages = {
        401: "El proveedor rechazó la credencial. Revisa la clave de la API en el servidor.",
        403: "El proveedor denegó el acceso. Revisa los permisos del proyecto y del modelo.",
        404: "El modelo o la ruta de la API no están disponibles. Revisa la configuración.",
        429: "Se alcanzó el límite temporal de solicitudes. Espera antes de volver a intentarlo.",
    }
    message = messages.get(response.status_code, "El proveedor no pudo procesar la solicitud.")
    return f"{message} (HTTP {response.status_code})"


class LLMService:
    def prompt(self, agent: str) -> tuple[str, str]:
        try:
            version, path = PROMPTS[agent]
        except KeyError as exc:
            raise ValueError(f"Agente no soportado: {agent}") from exc
        return version, path.read_text(encoding="utf-8").strip()

    def generate(self, agent: str, payload: dict) -> Generation:
        started = time.perf_counter()
        if not settings.uses_live_provider:
            result = self.demo(agent, payload)
            return Generation(result, round((time.perf_counter() - started) * 1000), "demo")
        _, instructions = self.prompt(agent)
        system = f"{instructions}\nReturn only valid JSON."
        prompt = json.dumps(payload, ensure_ascii=False)
        request = {
            "model": settings.ai_model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }
        if urlsplit(settings.ai_base_url).hostname == "api.openai.com":
            request["store"] = False
        if settings.production:
            request["max_completion_tokens"] = 4096
        # En la URL pública cada reserva de cupo autoriza una sola solicitud al proveedor.
        attempts = 1 if settings.production else 3
        with httpx.Client(timeout=35) as client:
            for attempt in range(attempts):
                response = client.post(
                    f"{settings.ai_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.ai_api_key.strip()}"},
                    json=request,
                )
                if not retryable(response) or attempt + 1 == attempts:
                    break
                delay = response.headers.get("retry-after", "").strip()
                if delay.isdecimal() and int(delay) > 30:
                    break
                time.sleep(int(delay) if delay.isdecimal() else 2 ** attempt)
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        return Generation(
            json.loads(content),
            round((time.perf_counter() - started) * 1000),
            data.get("model") or settings.ai_model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
        )

    def demo(self, agent: str, payload: dict) -> dict:
        if agent == "REQUIREMENTS":
            return demo_requirements(payload)
        if agent == "TESTING":
            return demo_tests(payload)
        raise ValueError(f"Agente no soportado: {agent}")
