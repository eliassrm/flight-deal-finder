"""Provider interface.

Every adapter implements `search(query) -> list[Itinerary]`. Adapters must be
honest about credentials: `is_available()` returns False if the env vars they
need are missing, and the orchestrator will skip them with a warning instead of
crashing.
"""
from __future__ import annotations

from typing import Protocol

from ..models import Itinerary, SearchQuery


class FlightProvider(Protocol):
    name: str

    def is_available(self) -> bool: ...

    async def search(self, query: SearchQuery) -> list[Itinerary]: ...


class ProviderError(Exception):
    """Raised when a provider can't answer (rate limit, auth, parse failure).
    The orchestrator catches and logs these rather than aborting the whole run."""


class ProviderUnavailable(ProviderError):
    """Raised when a provider is blocked or unusable for the whole current run."""
