"""Route + date expansion.

Three jobs:
  1. expand_airports — turn a metro code or single IATA into the set of nearby
     commercial airports within `radius_km`. Saves the user from listing every
     LGA/EWR/SWF themselves.
  2. date_pairs — every (depart, return) combination within the configured
     windows whose nights-between falls in trip_length.
  3. stitch_split_tickets — given lists of one-way outbound and one-way return
     itineraries, pair them by date compatibility and total them up. This is
     where 'book it as two one-ways' beats round-trip pricing.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

from .models import Itinerary, Leg, SearchQuery

DATA_DIR = Path(__file__).parent.parent / "data"


@dataclass(frozen=True)
class Airport:
    iata: str
    city: str
    country: str
    lat: float
    lon: float
    metro: str


def _load_airports() -> dict[str, Airport]:
    out: dict[str, Airport] = {}
    with (DATA_DIR / "airports.csv").open() as f:
        for row in csv.DictReader(f):
            out[row["iata"]] = Airport(
                iata=row["iata"],
                city=row["city"],
                country=row["country"],
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                metro=row["metro"],
            )
    return out


_AIRPORTS = _load_airports()
_METROS: dict[str, list[str]] = {}
for ap in _AIRPORTS.values():
    _METROS.setdefault(ap.metro, []).append(ap.iata)


def _haversine_km(a: Airport, b: Airport) -> float:
    R = 6371.0
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat = math.radians(b.lat - a.lat)
    dlon = math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def expand_airports(code: str, radius_km: int = 150) -> list[str]:
    """Expand one code into the realistic set of substitutes.

    - If `code` is a metro code (NYC, LON, ...), return every airport in that metro.
    - If `code` is an IATA we know, return that airport plus any airport in our
      table within radius_km.
    - Otherwise (unknown code), return [code] unchanged.
    """
    code = code.upper()
    if code in _METROS:
        return sorted(_METROS[code])
    if code not in _AIRPORTS:
        return [code]
    base = _AIRPORTS[code]
    result = {code}
    for ap in _AIRPORTS.values():
        if ap.iata == code:
            continue
        if _haversine_km(base, ap) <= radius_km:
            result.add(ap.iata)
    return sorted(result)


def date_pairs(
    depart_window: tuple[date, date],
    return_window: tuple[date, date] | None,
    trip_length: tuple[int, int],
) -> list[tuple[date, date | None]]:
    """Yield every (depart_date, return_date) combination within the windows
    whose nights-between is inside trip_length. One-way if return_window=None."""
    d0, d1 = depart_window
    days_d = (d1 - d0).days + 1
    departs = [d0 + timedelta(days=i) for i in range(days_d)]

    if return_window is None:
        return [(d, None) for d in departs]

    r0, r1 = return_window
    days_r = (r1 - r0).days + 1
    returns = [r0 + timedelta(days=i) for i in range(days_r)]
    lo, hi = trip_length

    out: list[tuple[date, date | None]] = []
    for d in departs:
        for r in returns:
            nights = (r - d).days
            if lo <= nights <= hi:
                out.append((d, r))
    return out


def stitch_split_tickets(
    outbound: Iterable[Itinerary],
    inbound: Iterable[Itinerary],
    min_layover_hours: int = 12,
) -> list[Itinerary]:
    """Pair every outbound one-way with every inbound one-way whose departure
    is at least `min_layover_hours` after the outbound arrival, producing a
    stitched "split-ticket" Itinerary whose price is the sum.

    The endpoints don't have to match exactly — that's the point of nearby-airport
    expansion. We bucket by (out.destination_metro, in.origin_metro) so JFK->NRT
    can stitch with HND->BOS even though the IATAs differ.
    """
    out_list = list(outbound)
    in_list = list(inbound)
    stitched: list[Itinerary] = []
    min_gap = timedelta(hours=min_layover_hours)

    def metro_of(iata: str) -> str:
        return _AIRPORTS[iata].metro if iata in _AIRPORTS else iata

    # Bucket inbound by origin-metro for O(N+M) instead of O(N*M) on large sets.
    by_origin_metro: dict[str, list[Itinerary]] = {}
    for ib in in_list:
        by_origin_metro.setdefault(metro_of(ib.origin), []).append(ib)

    for ob in out_list:
        dest_metro = metro_of(ob.destination)
        for ib in by_origin_metro.get(dest_metro, []):
            if ib.depart - ob.arrive < min_gap:
                continue
            combined_legs: list[Leg] = list(ob.legs) + list(ib.legs)
            it = Itinerary(
                legs=combined_legs,
                price=ob.price + ib.price,
                currency=ob.currency,
                provider=f"split:{ob.provider}+{ib.provider}",
                booking_url=None,
                is_split_ticket=True,
            )
            it.compute_dedupe_key()
            stitched.append(it)
    return stitched


def fan_out_queries(
    origins: list[str],
    destinations: list[str],
    depart_window: tuple[date, date],
    return_window: tuple[date, date] | None,
    trip_length: tuple[int, int],
    *,
    passengers: int,
    cabin: str,
    max_stops: int,
    currency: str,
    expand_nearby: bool,
    radius_km: int,
) -> list[SearchQuery]:
    """The full fan-out: expand both endpoints, sweep dates, return concrete queries."""
    if expand_nearby:
        origins = sorted({a for o in origins for a in expand_airports(o, radius_km)})
        destinations = sorted({a for d in destinations for a in expand_airports(d, radius_km)})

    pairs = date_pairs(depart_window, return_window, trip_length)

    queries: list[SearchQuery] = []
    for o in origins:
        for d in destinations:
            if o == d:
                continue
            for dep, ret in pairs:
                queries.append(
                    SearchQuery(
                        origin=o,
                        destination=d,
                        depart_date=dep,
                        return_date=ret,
                        passengers=passengers,
                        cabin=cabin,  # type: ignore[arg-type]
                        max_stops=max_stops,
                        currency=currency,
                    )
                )
    return queries
