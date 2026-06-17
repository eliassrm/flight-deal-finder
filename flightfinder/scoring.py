"""Convert (price, duration, stops) into a single comparable score.

We don't just sort by price — a $20 saving rarely justifies 12 extra hours and
two stops. The Scoring config carries weights you can tune. Lower score = better.
"""
from __future__ import annotations

from .config import Scoring
from .models import Itinerary


def score(it: Itinerary, w: Scoring) -> float:
    duration_h = it.total_duration_min / 60.0
    return it.price * w.w_price + duration_h * w.w_duration + it.stops * w.w_stops


def score_all(itins: list[Itinerary], w: Scoring) -> list[Itinerary]:
    for it in itins:
        it.score = score(it, w)
    itins.sort(key=lambda x: x.score or float("inf"))
    return itins
