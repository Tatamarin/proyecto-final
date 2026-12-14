"""Controles HTTP del portal público en Render."""
from urllib.parse import urlsplit

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

SAFE_METHODS = {"GET", "HEAD"}
HEADERS = {
    "Cache-Control": "no-store",
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
        "form-action 'self'; connect-src 'self'; img-src 'self' data:"
    ),
}


def error(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status)


class RenderMiddleware(BaseHTTPMiddleware):
    """Comprueba el dominio y el tamaño de la solicitud sin pedir credenciales."""

    def __init__(self, app, origin: str):
        super().__init__(app)
        self.host = urlsplit(origin).hostname

    async def dispatch(self, request: Request, call_next):
        if request.scope["path"] == "/livez" and request.method in SAFE_METHODS:
            response = await call_next(request)
        elif request.headers.getlist("host") != [self.host]:
            response = error(400, "Dominio no permitido.")
        elif request.method not in SAFE_METHODS:
            size = request.headers.get("content-length", "0")
            if "transfer-encoding" in request.headers or not size.isascii() or not size.isdigit() or len(size) > 8:
                response = error(411, "Se requiere una longitud de contenido válida.")
            elif int(size) > 128 * 1024:
                response = error(413, "Solicitud demasiado larga.")
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers.update(HEADERS)
        return response
