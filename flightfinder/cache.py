"""SQLite price-history store.

Every itinerary returned by a search is written with a fetched_at timestamp.
This is what makes 'watch over weeks' work: you can ask 'has the median price
on JFK->NRT for Aug 1-15 dropped in the last 7 days?' and answer it from the DB.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from .models import Itinerary, Leg

DB_PATH = Path.home() / ".flightfinder" / "history.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS itineraries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key TEXT NOT NULL,
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    depart_date TEXT NOT NULL,
    return_date TEXT,
    price REAL NOT NULL,
    currency TEXT NOT NULL,
    provider TEXT NOT NULL,
    stops INTEGER NOT NULL,
    duration_min INTEGER NOT NULL,
    is_split_ticket INTEGER NOT NULL,
    booking_url TEXT,
    legs_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_route_date ON itineraries(origin, destination, depart_date);
CREATE INDEX IF NOT EXISTS idx_fetched_at ON itineraries(fetched_at);
CREATE INDEX IF NOT EXISTS idx_dedupe ON itineraries(dedupe_key, fetched_at);
"""


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _legs_to_json(legs: list[Leg]) -> str:
    return json.dumps([
        {
            **{k: v for k, v in asdict(l).items() if k not in ("depart", "arrive")},
            "depart": l.depart.isoformat(),
            "arrive": l.arrive.isoformat(),
        }
        for l in legs
    ])


def save(itineraries: list[Itinerary]) -> int:
    if not itineraries:
        return 0
    with connect() as conn:
        rows = []
        for it in itineraries:
            rows.append(
                (
                    it.dedupe_key,
                    it.origin,
                    it.destination,
                    it.depart.date().isoformat(),
                    it.arrive.date().isoformat() if it.is_split_ticket or len(it.legs) > 1 else None,
                    it.price,
                    it.currency,
                    it.provider,
                    it.stops,
                    it.total_duration_min,
                    1 if it.is_split_ticket else 0,
                    it.booking_url,
                    _legs_to_json(it.legs),
                    it.fetched_at.isoformat(),
                )
            )
        conn.executemany(
            """INSERT INTO itineraries
               (dedupe_key, origin, destination, depart_date, return_date, price,
                currency, provider, stops, duration_min, is_split_ticket,
                booking_url, legs_json, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
    return len(rows)


def history(origin: str, destination: str, days: int = 30) -> list[dict]:
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
    with connect() as conn:
        cur = conn.execute(
            """SELECT depart_date, MIN(price) AS min_price, AVG(price) AS avg_price,
                      fetched_at
               FROM itineraries
               WHERE origin = ? AND destination = ? AND fetched_at >= ?
               GROUP BY depart_date, DATE(fetched_at)
               ORDER BY fetched_at DESC""",
            (origin.upper(), destination.upper(), cutoff),
        )
        return [dict(r) for r in cur.fetchall()]


def price_drops(threshold: float = 0.10, lookback_days: int = 7) -> list[dict]:
    """Return dedupe_keys whose latest price is `threshold` (fraction) lower than
    the median of the previous `lookback_days` observations. Used by watch mode."""
    cutoff = (datetime.utcnow() - timedelta(days=lookback_days)).isoformat()
    with connect() as conn:
        cur = conn.execute(
            """SELECT dedupe_key, origin, destination, depart_date,
                      MIN(CASE WHEN fetched_at >= ? THEN price END) AS latest_min,
                      AVG(price) AS avg_prev
               FROM itineraries
               GROUP BY dedupe_key
               HAVING latest_min IS NOT NULL
                  AND avg_prev > 0
                  AND latest_min < avg_prev * (1.0 - ?)""",
            (cutoff, threshold),
        )
        return [dict(r) for r in cur.fetchall()]
