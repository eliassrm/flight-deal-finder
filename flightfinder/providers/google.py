"""Google Flights adapter via fast-flights.

fast-flights reverse-engineers Google's protobuf API. No key required.
It's a scraper, so pin the version and expect breakage when Google ships.

We run the sync library in a thread pool to keep the orchestrator async.
"""
from __future__ import annotations

import asyncio
from datetime import datetime

from ..models import Itinerary, Leg, SearchQuery
from .base import FlightProvider, ProviderError, ProviderUnavailable

try:
    from fast_flights import FlightQuery, Passengers, create_filter, get_flights
    _AVAILABLE = True
    _IMPORT_ERROR = ""
except Exception as e:  # pragma: no cover - module is optional
    _AVAILABLE = False
    _IMPORT_ERROR = str(e)


class GoogleFlightsProvider(FlightProvider):
    name = "google"

    def is_available(self) -> bool:
        return _AVAILABLE

    async def search(self, query: SearchQuery) -> list[Itinerary]:
        if not _AVAILABLE:
            detail = f": {_IMPORT_ERROR}" if _IMPORT_ERROR else ""
            raise ProviderError(f"fast-flights not available{detail}")

        return await asyncio.to_thread(self._search_sync, query)

    def _search_sync(self, query: SearchQuery) -> list[Itinerary]:
        flights = [
            FlightQuery(
                date=query.depart_date.isoformat(),
                from_airport=query.origin,
                to_airport=query.destination,
            )
        ]
        if query.return_date:
            flights.append(
                FlightQuery(
                    date=query.return_date.isoformat(),
                    from_airport=query.destination,
                    to_airport=query.origin,
                )
            )

        filt = create_filter(
            flights=flights,
            trip="round-trip" if query.return_date else "one-way",
            seat=query.cabin.replace("_", "-"),
            passengers=Passengers(adults=query.passengers),
            max_stops=query.max_stops,
            currency=query.currency,
        )

        try:
            result = get_flights(filt)
        except Exception as e:
            if self._looks_like_consent_or_challenge_error(e):
                raise ProviderUnavailable(
                    "Google returned a consent/challenge page instead of flight data; "
                    "fast-flights cannot scrape this session. Try again later from a "
                    "different network/session, or enable Kiwi/Amadeus credentials."
                ) from e
            raise ProviderError(f"google flights: {e}") from e

        itineraries: list[Itinerary] = []
        # fast-flights 3.x returns a list-like ResultList of Flights objects.
        for f in result:
            try:
                carrier = self._carrier_code(getattr(f, "airlines", []))
                legs = [
                    Leg(
                        origin=seg.from_airport.code,
                        destination=seg.to_airport.code,
                        depart=self._simple_dt(seg.departure),
                        arrive=self._simple_dt(seg.arrival),
                        carrier=carrier,
                        flight_no="?",
                        duration_min=int(seg.duration),
                    )
                    for seg in getattr(f, "flights", [])
                ]
                if not legs:
                    continue
                it = Itinerary(
                    legs=legs,
                    price=float(getattr(f, "price", 0) or 0),
                    currency=query.currency,
                    provider=self.name,
                )
                it.compute_dedupe_key()
                itineraries.append(it)
            except Exception:
                # Skip malformed rows rather than abort the search.
                continue
        return itineraries

    @staticmethod
    def _simple_dt(value) -> datetime:
        year, month, day = value.date
        hour, minute = value.time
        return datetime(year, month, day, hour, minute)

    @staticmethod
    def _carrier_code(airlines) -> str:
        if not airlines:
            return "??"
        first = str(airlines[0]).upper()
        return first[:2] if first else "??"

    @staticmethod
    def _looks_like_consent_or_challenge_error(exc: Exception) -> bool:
        message = str(exc).lower()
        return (
            isinstance(exc, AttributeError)
            and "nonetype" in message
            and "text" in message
        ) or "consent.google.com" in message
