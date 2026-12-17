# Production Dockerfile for Harborlight — Big Bear Food Bank (PR QA-39)
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_HOME=/app

WORKDIR ${APP_HOME}

# Create non-root user for production container security
RUN groupadd --gid 10001 harborlight \
    && useradd --uid 10001 --gid harborlight --shell /usr/sbin/nologin --create-home harborlight

COPY pyproject.toml ./
COPY app ./app

RUN pip install --upgrade pip \
    && pip install fastapi uvicorn[standard] pydantic

RUN chown -R harborlight:harborlight ${APP_HOME}
USER harborlight

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
