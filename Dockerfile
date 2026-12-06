FROM python:3.13-slim

LABEL org.opencontainers.image.title="hevy-intervals-sync" \
      org.opencontainers.image.description="Sync Hevy strength workouts to Intervals.icu" \
      org.opencontainers.image.source="https://github.com/RyRyMason/hevy-intervals-sync" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd --uid 1000 --no-create-home --shell /usr/sbin/nologin app \
 && mkdir -p /data && chown app:app /data

COPY hevy_intervals_sync ./hevy_intervals_sync

USER 1000:1000
VOLUME ["/data"]

HEALTHCHECK --interval=5m --timeout=10s --start-period=2m --retries=2 \
  CMD ["python", "-m", "hevy_intervals_sync", "healthcheck"]

ENTRYPOINT ["python", "-m", "hevy_intervals_sync"]
CMD ["run"]
