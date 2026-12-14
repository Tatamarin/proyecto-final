FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin sdlc
COPY app ./app
COPY prompts ./prompts
COPY alembic.ini ./alembic.ini
COPY migrations ./migrations
COPY scripts ./scripts
USER sdlc
CMD ["sh", "-c", "alembic upgrade head && exec python -m app.serve"]
