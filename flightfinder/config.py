"""YAML config loader with pydantic validation."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, field_validator


class NearbyAirports(BaseModel):
    enabled: bool = True
    radius_km: int = 150


class Scoring(BaseModel):
    w_price: float = 1.0
    w_duration: float = 8.0
    w_stops: float = 40.0


class Watch(BaseModel):
    interval_hours: int = 6
    drop_threshold: float = 0.10
    alert_webhook: str = ""


class Config(BaseModel):
    origins: list[str]
    destinations: list[str]
    depart_window: list[date]
    return_window: list[date] | None = None
    trip_length: list[int] = [7, 14]
    passengers: int = 1
    cabin: Literal["economy", "premium_economy", "business", "first"] = "economy"
    max_stops: int = 2
    currency: str = "USD"
    nearby_airports: NearbyAirports = NearbyAirports()
    split_tickets: bool = True
    hidden_city: bool = False
    providers: list[str] = ["kiwi", "google", "amadeus"]
    scoring: Scoring = Scoring()
    watch: Watch = Watch()

    @field_validator("origins", "destinations")
    @classmethod
    def uppercase_codes(cls, v: list[str]) -> list[str]:
        return [c.strip().upper() for c in v]

    @field_validator("depart_window", "return_window")
    @classmethod
    def validate_window(cls, v):
        if v is None:
            return v
        if len(v) != 2 or v[0] > v[1]:
            raise ValueError("window must be [start_date, end_date] with start <= end")
        return v

    @field_validator("trip_length")
    @classmethod
    def validate_trip_length(cls, v):
        if len(v) != 2 or v[0] > v[1] or v[0] < 0:
            raise ValueError("trip_length must be [min_nights, max_nights]")
        return v


def load_config(path: str | Path) -> Config:
    raw = yaml.safe_load(Path(path).read_text())
    return Config(**raw)
