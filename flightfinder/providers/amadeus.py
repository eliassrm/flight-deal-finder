"""Amadeus Self-Service flight-offers adapter.

Free tier: https://developers.amadeus.com. OAuth2 client credentials.
Endpoint: GET /v2/shopping/flight-offers
"""
from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from ..models import Itinerary, Leg, SearchQuery
from .base import FlightProvider, ProviderError

AMADEUS_BASE = "https://test.api.amadeus.com"
CABIN_MAP = {
    "economy": "ECONOMY",
    "premium_economy": "PREMIUM_ECONOMY",
    "business": "BUSINESS",
    "first": "FIRST",
}


class AmadeusProvider(FlightProvider):
    name = "amadeus"

    def __init__(self) -> None:
        self.client_id = os.environ.get("AMADEUS_CLIENT_ID", "")
        self.client_secret = os.environ.get("AMADEUS_CLIENT_SECRET", "")
        self._token: str | None = None
        self._token_expiry: float = 0.0

    def is_available(self) -> bool:
        return bool(self.client_id and self.client_secret)

    async def _ensure_token(self, client: httpx.AsyncClient) -> str:
        if self._token and time.time() < self._token_expiry - 60:
            return self._token
        r = await client.post(
            f"{AMADEUS_BASE}/v1/security/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if r.status_code >= 400:
            raise ProviderError(f"amadeus auth {r.status_code}: {r.text[:200]}")
        data = r.json()
        self._token = data["access_token"]
        self._token_expiry = time.time() + int(data.get("expires_in", 1800))
        return self._token

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    async def search(self, query: SearchQuery) -> list[Itinerary]:
        if not self.is_available():
            raise ProviderError("AMADEUS_CLIENT_ID/SECRET not set")

        params: dict[str, Any] = {
            "originLocationCode": query.origin,
            "destinationLocationCode": query.destination,
            "departureDate": query.depart_date.isoformat(),
            "adults": query.passengers,
            "travelClass": CABIN_MAP[query.cabin],
            "max": 50,
            "currencyCode": query.currency,
            "nonStop": "false",
        }
        if query.return_date:
            params["returnDate"] = query.return_date.isoformat()

        async with httpx.AsyncClient(timeout=30) as client:
            token = await self._ensure_token(client)
            r = await client.get(
                f"{AMADEUS_BASE}/v2/shopping/flight-offers",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            if r.status_code >= 400:
                raise ProviderError(f"amadeus {r.status_code}: {r.text[:200]}")
            data = r.json()

        return [self._parse(offer, query) for offer in data.get("data", [])]

    def _parse(self, offer: dict, query: SearchQuery) -> Itinerary:
        legs: list[Leg] = []
        for itin in offer.get("itineraries", []):
            for seg in itin.get("segments", []):
                dep = datetime.fromisoformat(seg["departure"]["at"])
                arr = datetime.fromisoformat(seg["arrival"]["at"])
                legs.append(
                    Leg(
                        origin=seg["departure"]["iataCode"],
                        destination=seg["arrival"]["iataCode"],
                        depart=dep,
                        arrive=arr,
                        carrier=seg["carrierCode"],
                        flight_no=seg["number"],
                        duration_min=int((arr - dep).total_seconds() // 60),
                    )
                )
        it = Itinerary(
            legs=legs,
            price=float(offer["price"]["grandTotal"]),
            currency=offer["price"].get("currency", query.currency),
            provider=self.name,
        )
        it.compute_dedupe_key()
        return it
