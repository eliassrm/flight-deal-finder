"""The orchestrator.

run(config) is the entry point. It:
  1. Fans out origins x destinations x date-pairs into SearchQuery objects.
  2. Asks every enabled+available provider in parallel.
  3. Optionally runs the same fan-out as one-ways (outbound/inbound) and
     stitches them into split-ticket itineraries.
  4. Dedupes by (carrier, flight#, date) collapsing duplicates across providers
     to the cheapest copy.
  5. Scores and sorts.
  6. Persists everything to the SQLite cache.

The fan-out can balloon fast. We cap concurrent provider calls with a semaphore
so we don't get rate-limited.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from datetime import date
from typing import Iterable

from .cache import save
from .config import Config
from .models import Itinerary, SearchQuery
from .providers import ALL_PROVIDERS
from .providers.base import FlightProvider, ProviderError, ProviderUnavailable
from .routing import fan_out_queries, stitch_split_tickets
from .scoring import score_all

log = logging.getLogger("flightfinder")
_logged_provider_errors: set[tuple[str, str]] = set()
_URL_RE = re.compile(r"https?://\S+")

# Max concurrent provider calls. Tune based on rate limits.
DEFAULT_CONCURRENCY = 6


class SearchAborted(RuntimeError):
    """Raised when a configured provider cannot continue this search run."""


def _select_providers(names: list[str]) -> list[FlightProvider]:
    out: list[FlightProvider] = []
    for n in names:
        cls = ALL_PROVIDERS.get(n)
        if cls is None:
            log.warning("unknown provider %s; skipping", n)
            continue
        instance = cls()
        if not instance.is_available():
            log.warning("provider %s skipped (credentials/library missing)", n)
            continue
        out.append(instance)
    return out


async def _one_query(
    provider: FlightProvider,
    q: SearchQuery,
    sem: asyncio.Semaphore,
) -> list[Itinerary]:
    async with sem:
        try:
            return await provider.search(q)
        except ProviderUnavailable as e:
            message = str(e)
            summary = _URL_RE.sub("<url>", message)
            log.error("%s provider unavailable: %s", provider.name, summary)
            raise SearchAborted(f"{provider.name}: {summary}") from e
        except ProviderError as e:
            message = str(e)
            summary = _URL_RE.sub("<url>", message)
            key = (provider.name, summary)
            if key not in _logged_provider_errors:
                _logged_provider_errors.add(key)
                log.warning("%s provider failed for one or more queries: %s", provider.name, summary)
            log.debug("%s %s: %s", provider.name, q.key(), message)
            return []
        except Exception as e:  # noqa: BLE001
            log.exception("%s %s: unexpected: %s", provider.name, q.key(), e)
            return []


async def _gather(
    providers: list[FlightProvider],
    queries: list[SearchQuery],
    concurrency: int,
) -> list[Itinerary]:
    sem = asyncio.Semaphore(concurrency)
    tasks = [
        asyncio.create_task(_one_query(p, q, sem))
        for q in queries
        for p in providers
    ]
    try:
        results = await asyncio.gather(*tasks)
    except SearchAborted:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    return [it for batch in results for it in batch]


def _dedupe(itins: Iterable[Itinerary]) -> list[Itinerary]:
    """Collapse same-flight duplicates across providers to the cheapest copy."""
    best: dict[str, Itinerary] = {}
    for it in itins:
        key = it.dedupe_key or it.compute_dedupe_key()
        existing = best.get(key)
        if existing is None or it.price < existing.price:
            best[key] = it
    return list(best.values())


async def run(config: Config, *, concurrency: int = DEFAULT_CONCURRENCY) -> list[Itinerary]:
    providers = _select_providers(config.providers)
    if not providers:
        raise RuntimeError(
            "No providers available. Set KIWI_API_KEY / AMADEUS_CLIENT_ID-SECRET, "
            "or `pip install fast-flights` for the Google adapter."
        )

    depart_window = (config.depart_window[0], config.depart_window[1])
    return_window = (
        (config.return_window[0], config.return_window[1])
        if config.return_window else None
    )
    trip_length = (config.trip_length[0], config.trip_length[1])

    # 1) Round-trip queries
    rt_queries = fan_out_queries(
        origins=config.origins,
        destinations=config.destinations,
        depart_window=depart_window,
        return_window=return_window,
        trip_length=trip_length,
        passengers=config.passengers,
        cabin=config.cabin,
        max_stops=config.max_stops,
        currency=config.currency,
        expand_nearby=config.nearby_airports.enabled,
        radius_km=config.nearby_airports.radius_km,
    )

    log.info(
        "fanned out %d queries across %d providers (%s)",
        len(rt_queries), len(providers), ", ".join(p.name for p in providers),
    )
    rt_results = await _gather(providers, rt_queries, concurrency)

    all_itins: list[Itinerary] = list(rt_results)

    # 2) Split-ticket: search one-ways in both directions and stitch
    if config.split_tickets and return_window is not None:
        ow_out = fan_out_queries(
            origins=config.origins,
            destinations=config.destinations,
            depart_window=depart_window,
            return_window=None,
            trip_length=trip_length,
            passengers=config.passengers,
            cabin=config.cabin,
            max_stops=config.max_stops,
            currency=config.currency,
            expand_nearby=config.nearby_airports.enabled,
            radius_km=config.nearby_airports.radius_km,
        )
        ow_in = fan_out_queries(
            origins=config.destinations,
            destinations=config.origins,
            depart_window=return_window,
            return_window=None,
            trip_length=trip_length,
            passengers=config.passengers,
            cabin=config.cabin,
            max_stops=config.max_stops,
            currency=config.currency,
            expand_nearby=config.nearby_airports.enabled,
            radius_km=config.nearby_airports.radius_km,
        )
        out_itins = await _gather(providers, ow_out, concurrency)
        in_itins = await _gather(providers, ow_in, concurrency)
        stitched = stitch_split_tickets(out_itins, in_itins)
        log.info(
            "split-ticket: %d outbound x %d inbound -> %d stitched pairs",
            len(out_itins), len(in_itins), len(stitched),
        )
        all_itins.extend(stitched)

    deduped = _dedupe(all_itins)
    scored = score_all(deduped, config.scoring)

    saved = save(scored)
    log.info("saved %d itineraries to history", saved)
    return scored


# Convenience sync wrapper for the CLI.
def run_sync(config: Config, *, concurrency: int = DEFAULT_CONCURRENCY) -> list[Itinerary]:
    return asyncio.run(run(config, concurrency=concurrency))
