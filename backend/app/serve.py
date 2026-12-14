"""Arranque dentro de Docker con la URL publicada por Compose."""

import logging
import os

import uvicorn


def show_local_url(record: logging.LogRecord) -> bool:
    if record.msg.startswith("Uvicorn running on "):
        record.msg = "Interfaz web disponible en http://localhost:%s/"
        record.args = (os.environ.get("SDLC_API_PORT", "8000"),)
    return True


if __name__ == "__main__":
    logging.getLogger("uvicorn.error").addFilter(show_local_url)
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000)
