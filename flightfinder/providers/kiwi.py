"""Kiwi Tequila API adapter.

Tequila is Kiwi's affiliate API. Two endpoints matter for us:
  - /v2/search           round-trip / one-way between two airports
  - /nomad               true multi-origin/multi-destination (we don't use it
                          here because we already fan out at the orchestrator
                          level, but it's the right place to add it later).

Docs: https://tequila.kiwi.com/portal/docs/tequila_api
Auth: header `apikey: <KIWI_API_KEY>`
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from ..models import Itinerary, Leg, SearchQuery
from .base import FlightProvider, ProviderError

KIWI_BASE = "https://api.tequila.kiwi.com"
CABIN_MAP = {
    "economy": "M",
    "premium_economy": "W",
    "business": "C",
    "first": "F",
}


class KiwiProvider(FlightProvider):
    name = "kiwi"

    def __init__(self) -> None:
        self.api_key = os.environ.get("KIWI_API_KEY", "")

    def is_available(self) -> bool:
        return bool(self.api_key)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    async def search(self, query: SearchQuery) -> list[Itinerary]:
        if not self.is_available():
            raise ProviderError("KIWI_API_KEY not set")

        params: dict[str, Any] = {
            "fly_from": query.origin,
            "fly_to": query.destination,
            "date_from": query.depart_date.strftime("%d/%m/%Y"),
            "date_to": query.depart_date.strftime("%d/%m/%Y"),
            "adults": query.passengers,
            "selected_cabins": CABIN_MAP[query.cabin],
            "max_stopovers": query.max_stops,
            "curr": query.currency,
            "limit": 50,
            "sort": "price",
        }
        if query.return_date:
            params["return_from"] = query.return_date.strftime("%d/%m/%Y")
            params["return_to"] = query.return_date.strftime("%d/%m/%Y")

        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{KIWI_BASE}/v2/search",
                params=params,
                headers={"apikey": self.api_key},
            )
            if r.status_code >= 400:
                raise ProviderError(f"kiwi {r.status_code}: {r.text[:200]}")
            data = r.json()

        return [self._parse(item, query) for item in data.get("data", [])]

    def _parse(self, item: dict, query: SearchQuery) -> Itinerary:
        legs: list[Leg] = []
        for r in item.get("route", []):
            legs.append(
                Leg(
                    origin=r["flyFrom"],
                    destination=r["flyTo"],
                    depart=datetime.fromisoformat(r["local_departure"].replace("Z", "")),
                    arrive=datetime.fromisoformat(r["local_arrival"].replace("Z", "")),
                    carrier=r["airline"],
                    flight_no=str(r["flight_no"]),
                    duration_min=int((datetime.fromisoformat(r["local_arrival"].replace("Z", ""))
                                     - datetime.fromisoformat(r["local_departure"].replace("Z", "")))
                                     .total_seconds() // 60),
                )
            )
        it = Itinerary(
            legs=legs,
            price=float(item["price"]),
            currency=query.currency,
            provider=self.name,
            booking_url=item.get("deep_link"),
        )
        it.compute_dedupe_key()
        return it
