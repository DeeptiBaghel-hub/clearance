# Backend image (build from the repository root:  docker build -f backend/Dockerfile -t clearance-api .)
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ANONYMIZED_TELEMETRY=False \
    DATA_DIR=/app/data \
    CHROMA_DIR=/var/lib/clearance/chroma \
    DB_PATH=/var/lib/clearance/clearance.db

WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

COPY backend/app ./app
COPY backend/data ./data

# Runtime state (vector index + SQLite) lives outside the code, owned by an unprivileged user.
RUN useradd --create-home app && mkdir -p /var/lib/clearance && chown app /var/lib/clearance
USER app

EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
