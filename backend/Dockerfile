FROM python:3.13-slim

# ffmpeg/ffprobe for video processing
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY alembic.ini .
RUN useradd --create-home skillos && mkdir -p /data/storage && chown -R skillos /data
USER skillos

ENV SKILLOS_STORAGE_DIR=/data/storage \
    PYTHONUNBUFFERED=1 \
    # Trust X-Forwarded-For/Proto only from these addresses (your load balancer or ingress).
    # "*" is fine when the container is reachable only through the load balancer.
    FORWARDED_ALLOW_IPS="*" \
    # Processes per container. Prefer 1 and scale with replicas: each process keeps its own metrics.
    WEB_CONCURRENCY=1
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"
# Run migrations as a separate step before starting new API versions: `alembic upgrade head`.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --workers ${WEB_CONCURRENCY} --timeout-graceful-shutdown 20"]
