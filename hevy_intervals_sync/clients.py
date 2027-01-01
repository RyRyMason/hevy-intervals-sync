"""Thin clients for the Hevy and Intervals.icu APIs."""

from __future__ import annotations

from typing import Iterator

import requests

from .http import USER_AGENT, request


class HevyClient:
    """Hevy public API (requires Hevy Pro). Docs: https://api.hevyapp.com/docs/"""

    PAGE_SIZE = 10  # API maximum

    def __init__(self, api_key: str, base_url: str = "https://api.hevyapp.com",
                 session: requests.Session | None = None):
        self.base_url = base_url
        self.session = session or requests.Session()
        self.session.headers.update(
            {"api-key": api_key, "accept": "application/json", "user-agent": USER_AGENT}
        )

    def workouts_page(self, page: int) -> dict:
        resp = request(
            self.session, "Hevy", "GET", f"{self.base_url}/v1/workouts",
            params={"page": page, "pageSize": self.PAGE_SIZE},
        )
        return resp.json()

    def iter_workouts(self, max_pages: int | None = None) -> Iterator[dict]:
        """Yield workouts newest first."""
        page = 1
        while True:
            data = self.workouts_page(page)
            yield from data.get("workouts", [])
            page_count = int(data.get("page_count") or 1)
            if page >= page_count or (max_pages is not None and page >= max_pages):
                return
            page += 1


class IntervalsClient:
    """Intervals.icu API, authenticated with a personal API key."""

    def __init__(self, api_key: str, athlete_id: str = "0",
                 base_url: str = "https://intervals.icu",
                 session: requests.Session | None = None):
        self.base_url = base_url
        self.athlete_id = athlete_id
        self.session = session or requests.Session()
        self.session.auth = ("API_KEY", api_key)
        self.session.headers.update({"accept": "application/json", "user-agent": USER_AGENT})

    def athlete(self) -> dict:
        resp = request(self.session, "Intervals.icu", "GET",
                       f"{self.base_url}/api/v1/athlete/{self.athlete_id}")
        return resp.json()

    def upsert_activities(self, activities: list[dict]) -> list[dict]:
        """Create or update manual activities, matched on external_id.

        The bulk manual-activity endpoint upserts on external_id by default, so
        re-sending an edited Hevy workout updates the existing activity rather
        than creating a duplicate.
        """
        resp = request(
            self.session, "Intervals.icu", "POST",
            f"{self.base_url}/api/v1/athlete/{self.athlete_id}/activities/manual/bulk",
            json=activities,
        )
        body = resp.json() if resp.content else []
        return body if isinstance(body, list) else [body]

    def set_strength(self, activity_id: str, strength: dict) -> None:
        """Replace the activity's structured sets. Fields not sent are left alone."""
        request(self.session, "Intervals.icu", "PUT",
                f"{self.base_url}/api/v1/activity/{activity_id}",
                json={"strength": strength})
