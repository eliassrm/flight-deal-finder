"""Google Flights adapter via fast-flights.

fast-flights reverse-engineers Google's protobuf API. No key required.
It's a scraper, so pin the version and expect breakage when Google ships.

We run the sync library in a thread pool to keep the orchestrator async.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from ..models import Itinerary, Leg, SearchQuery
from .base import FlightProvider, ProviderError

try:
    from fast_flights import FlightData, Passengers, create_filter, get_flights
    _AVAILABLE = True
except Exception:  # pragma: no cover - module is optional
    _AVAILABLE = False


class GoogleFlightsProvider(FlightProvider):
    name = "google"

    def is_available(self) -> bool:
        return _AVAILABLE

    async def search(self, query: SearchQuery) -> list[Itinerary]:
        if not _AVAILABLE:
            raise ProviderError("fast-flights not installed")

        return await asyncio.to_thread(self._search_sync, query)

    def _search_sync(self, query: SearchQuery) -> list[Itinerary]:
        flight_data = [
            FlightData(
                date=query.depart_date.isoformat(),
                from_airport=query.origin,
                to_airport=query.destination,
            )
        ]
        if query.return_date:
            flight_data.append(
                FlightData(
                    date=query.return_date.isoformat(),
                    from_airport=query.destination,
                    to_airport=query.origin,
                )
            )

        filt = create_filter(
            flight_data=flight_data,
            trip="round-trip" if query.return_date else "one-way",
            seat=query.cabin.replace("_", "-"),
            passengers=Passengers(adults=query.passengers),
            max_stops=query.max_stops,
        )

        try:
            result = get_flights(filter=filt, currency=query.currency)
        except Exception as e:
            raise ProviderError(f"google flights: {e}") from e

        itineraries: list[Itinerary] = []
        # fast-flights returns a `Result` with `flights: list[Flight]`. The
        # exact shape has shifted across releases; treat fields defensively.
        for f in getattr(result, "flights", []):
            try:
                # Best-effort parse. Google Flights summary doesn't give us
                # per-segment carrier/flight#, so we build a single synthetic
                # leg from departure/arrival; orchestrator dedupe falls back
                # on (origin, dest, date, price) when carrier is unknown.
                depart_str = getattr(f, "departure", None) or getattr(f, "depart", "")
                arrive_str = getattr(f, "arrival", None) or getattr(f, "arrive", "")
                depart_dt = self._parse_dt(depart_str, query.depart_date)
                arrive_dt = self._parse_dt(arrive_str, query.depart_date)
                if arrive_dt < depart_dt:
                    arrive_dt += timedelta(days=1)
                price = self._parse_price(getattr(f, "price", "0"))
                leg = Leg(
                    origin=query.origin,
                    destination=query.destination,
                    depart=depart_dt,
                    arrive=arrive_dt,
                    carrier=getattr(f, "name", "??")[:2].upper(),
                    flight_no="?",
                    duration_min=int((arrive_dt - depart_dt).total_seconds() // 60),
                )
                it = Itinerary(
                    legs=[leg],
                    price=price,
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
    def _parse_dt(s: str, base_date) -> datetime:
        """Google Flights returns times like '10:30 AM on Fri, Aug 1'. We accept
        either a full ISO string or a time-of-day and combine with base_date."""
        s = (s or "").strip()
        if not s:
            return datetime.combine(base_date, datetime.min.time())
        try:
            return datetime.fromisoformat(s)
        except ValueError:
            pass
        # Try "HH:MM AM/PM"
        for fmt in ("%I:%M %p", "%H:%M"):
            try:
                t = datetime.strptime(s.split(" on ")[0], fmt).time()
                return datetime.combine(base_date, t)
            except ValueError:
                continue
        return datetime.combine(base_date, datetime.min.time())

    @staticmethod
    def _parse_price(s) -> float:
        if isinstance(s, (int, float)):
            return float(s)
        digits = "".join(c for c in str(s) if c.isdigit() or c == ".")
        return float(digits) if digits else 0.0
