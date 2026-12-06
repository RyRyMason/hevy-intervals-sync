FROM python:3.13-slim

LABEL org.opencontainers.image.title="hevy-intervals-sync" \
      org.opencontainers.image.description="Sync Hevy strength workouts to Intervals.icu" \
      org.opencontainers.image.source="https://github.com/RyRyMason/hevy-intervals-sync" \
      org.opencontainers.image.licenses="MIT" \
      net.unraid.docker.icon="https://raw.githubusercontent.com/RyRyMason/hevy-intervals-sync/main/assets/icon.png"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    PUID=1000 \
    PGID=1000

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir -p /data

COPY hevy_intervals_sync ./hevy_intervals_sync

# Starts as root only to hand /data to PUID:PGID, then drops to that user.
VOLUME ["/data"]

HEALTHCHECK --interval=5m --timeout=10s --start-period=2m --retries=2 \
  CMD ["python", "-m", "hevy_intervals_sync", "healthcheck"]

ENTRYPOINT ["python", "-m", "hevy_intervals_sync"]
CMD ["run"]
