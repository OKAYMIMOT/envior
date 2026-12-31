FROM python:3.12-slim-bookworm

WORKDIR /app

RUN apt-get update && \
    apt-get upgrade -y --no-install-recommends && \
    apt-get install -y --no-install-recommends git && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md LICENSE AGENTS.md ./
COPY docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md ./docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md
COPY packages ./packages
COPY workers ./workers
COPY apps/control-plane ./apps/control-plane
COPY templates ./templates

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir . uvicorn boto3 httpx && \
    useradd -m appuser && \
    chown -R appuser:appuser /app

USER appuser
ENV PYTHONPATH=/app:/app/apps/control-plane
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
