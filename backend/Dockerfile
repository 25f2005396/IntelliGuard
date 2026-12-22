# The API and its vision process. Built with the repository root as context.
FROM python:3.14-slim

# OpenCV needs these two libraries even without a window.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    IG_STORAGE_DIR=/data/storage IG_MODELS_DIR=/data/models \
    YOLO_CONFIG_DIR=/tmp/ultralytics
WORKDIR /srv/backend

# The large packages first, so that a change of the code does not install them again.
COPY backend/requirements.txt backend/requirements-vision.txt ./
RUN pip install -r requirements.txt && pip install -r requirements-vision.txt

COPY backend/alembic.ini ./
COPY backend/app ./app

RUN useradd --uid 10001 --create-home intelliguard \
    && mkdir -p /data/storage /data/models \
    && chown -R intelliguard /data
USER intelliguard
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health/ready', timeout=8)"]

# One process on purpose: cameras, live connections and sign-in limits are held in its memory.
# Addresses from the proxy are trusted, so this port must be reachable only by the proxy.
CMD ["sh", "-c", "python -m alembic upgrade head && exec python -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*' --timeout-graceful-shutdown 20"]
