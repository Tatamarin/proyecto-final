FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY prompts ./prompts
COPY alembic.ini ./alembic.ini
COPY migrations ./migrations
CMD ["sh", "-c", "alembic upgrade head && exec python -m app.serve"]
