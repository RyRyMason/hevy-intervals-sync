"""Shared HTTP helper with retries for rate limits and server errors."""

from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger(__name__)

RETRY_STATUSES = {429, 500, 502, 503, 504}
USER_AGENT = "hevy-intervals-sync/1.0 (+self-hosted)"


class ApiError(RuntimeError):
    def __init__(self, service: str, status: int | None, message: str):
        self.service = service
        self.status = status
        super().__init__(f"{service}: {message}")


def request(
    session: requests.Session,
    service: str,
    method: str,
    url: str,
    *,
    attempts: int = 4,
    timeout: float = 30,
    **kwargs,
) -> requests.Response:
    delay = 2.0
    for attempt in range(1, attempts + 1):
        try:
            resp = session.request(method, url, timeout=timeout, **kwargs)
        except requests.RequestException as exc:
            if attempt == attempts:
                raise ApiError(service, None, f"network error: {exc}") from exc
            log.warning("%s network error (%s), retrying in %.0fs", service, exc, delay)
            time.sleep(delay)
            delay *= 2
            continue

        if resp.status_code in RETRY_STATUSES and attempt < attempts:
            wait = delay
            retry_after = resp.headers.get("Retry-After", "")
            if retry_after.isdigit():
                wait = max(wait, float(retry_after))
            log.warning("%s returned %s, retrying in %.0fs", service, resp.status_code, wait)
            time.sleep(wait)
            delay *= 2
            continue

        if resp.status_code in (401, 403):
            raise ApiError(service, resp.status_code, "authentication failed - check the API key")
        if resp.status_code >= 400:
            raise ApiError(service, resp.status_code, f"HTTP {resp.status_code}: {resp.text[:300]}")
        return resp

    raise ApiError(service, None, "retries exhausted")  # pragma: no cover
