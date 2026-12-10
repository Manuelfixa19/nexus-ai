FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    NEXUS_HOSTED=1 \
    NEXUS_WORKDIR=/app/workspace \
    NEXUS_MAX_TOOLS=read

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p /app/workspace \
    && useradd --create-home --uid 1000 nexus \
    && chown -R nexus:nexus /app

USER nexus

EXPOSE 8080

# 1 worker com threads: o streaming (SSE) precisa de várias conexões abertas.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8080} --workers 1 --threads 24 --worker-class gthread --timeout 0 --graceful-timeout 30 --access-logfile - web.server:app"]
