"""Arranque de un solo proceso para Docker Compose y Render."""

import logging
import os

import uvicorn


def show_local_url(record: logging.LogRecord) -> bool:
    if record.msg.startswith("Uvicorn running on "):
        record.msg = "Interfaz web disponible en http://localhost:%s/"
        record.args = (os.environ.get("SDLC_API_PORT", "8000"),)
    return True


if __name__ == "__main__":
    if not os.getenv("PORT"):
        logging.getLogger("uvicorn.error").addFilter(show_local_url)
    uvicorn.run(
        "app.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")),
        proxy_headers=False, server_header=False, workers=1,
    )
