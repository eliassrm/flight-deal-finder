"""Core data structures.

An Itinerary is what the user ultimately compares: total price, the legs,
where it came from, when it was quoted. A Leg is one flight segment.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, date
from typing import Literal, Optional


Cabin = Literal["economy", "premium_economy", "business", "first"]


@dataclass(frozen=True)
class Leg:
    origin: str                 # IATA, e.g. "JFK"
    destination: str            # IATA
    depart: datetime            # local time at origin
    arrive: datetime            # local time at destination
    carrier: str                # IATA airline code, e.g. "JL"
    flight_no: str
    duration_min: int

    @property
    def is_red_eye(self) -> bool:
        return self.depart.hour >= 21 or self.depart.hour < 6


@dataclass
class Itinerary:
    legs: list[Leg]
    price: float
    currency: str
    provider: str               # "kiwi" | "google" | "amadeus"
    booking_url: Optional[str] = None
    fetched_at: datetime = field(default_factory=datetime.utcnow)
    # Set by the stitching layer when this itinerary is two separately-booked one-ways.
    is_split_ticket: bool = False
    # Score is filled in by scoring.py.
    score: Optional[float] = None
    # For dedupe.
    dedupe_key: str = ""

    @property
    def origin(self) -> str:
        return self.legs[0].origin

    @property
    def destination(self) -> str:
        return self.legs[-1].destination

    @property
    def depart(self) -> datetime:
        return self.legs[0].depart

    @property
    def arrive(self) -> datetime:
        return self.legs[-1].arrive

    @property
    def total_duration_min(self) -> int:
        return int((self.arrive - self.depart).total_seconds() // 60)

    @property
    def stops(self) -> int:
        # number of changes of plane
        return max(0, len(self.legs) - 1)

    def compute_dedupe_key(self) -> str:
        """Two itineraries are 'the same' if same legs (carrier+flight#+date+route)
        ignoring provider and price. Used to collapse duplicates across providers."""
        parts = []
        for l in self.legs:
            parts.append(
                f"{l.carrier}{l.flight_no}/{l.origin}-{l.destination}/"
                f"{l.depart:%Y%m%d%H%M}"
            )
        self.dedupe_key = "|".join(parts)
        return self.dedupe_key


@dataclass
class SearchQuery:
    """A single concrete query handed to a provider. The orchestrator generates
    many of these by fanning out across origins x destinations x date pairs."""
    origin: str
    destination: str
    depart_date: date
    return_date: Optional[date]      # None = one-way
    passengers: int = 1
    cabin: Cabin = "economy"
    max_stops: int = 2
    currency: str = "USD"

    def key(self) -> str:
        rd = self.return_date.isoformat() if self.return_date else "ow"
        return f"{self.origin}-{self.destination}/{self.depart_date}/{rd}/{self.cabin}/{self.passengers}"
