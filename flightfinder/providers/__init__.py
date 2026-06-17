"""Provider adapters. Each implements the FlightProvider protocol from .base."""
from .base import FlightProvider
from .kiwi import KiwiProvider
from .google import GoogleFlightsProvider
from .amadeus import AmadeusProvider

ALL_PROVIDERS: dict[str, type[FlightProvider]] = {
    "kiwi": KiwiProvider,
    "google": GoogleFlightsProvider,
    "amadeus": AmadeusProvider,
}
