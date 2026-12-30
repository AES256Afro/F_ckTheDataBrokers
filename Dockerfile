# Web interface image. Pure Python: no packages are installed, so the image is the slim base plus the source.
FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    HOME=/data \
    FDB_WEB_DATA=/data \
    FDB_WEB_BIND=0.0.0.0 \
    FDB_WEB_PORT=8080

WORKDIR /app
COPY LICENSE policy.md ./
COPY src/fuck_data_brokers ./src/fuck_data_brokers
COPY src/fdb_web ./src/fdb_web
RUN mkdir -p /data && chown 10001:10001 /data

USER 10001:10001
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('FDB_WEB_PORT', '8080') + '/healthz', timeout=4)"]
CMD ["python", "-m", "fdb_web"]
