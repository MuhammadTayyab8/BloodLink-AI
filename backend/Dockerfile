# Backend image for Cloud Run
FROM python:3.13-slim

RUN pip install --no-cache-dir uv==0.8.14
WORKDIR /code

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY scripts ./scripts

# Cloud Run provides $PORT (default 8080)
CMD ["sh", "-c", "uv run --no-dev uvicorn app.fast_api_app:app --host 0.0.0.0 --port ${PORT:-8080}"]
