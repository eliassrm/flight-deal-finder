"""Render results as a Rich table, CSV, or JSON."""
from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path

from rich.console import Console
from rich.table import Table

from .models import Itinerary


def _fmt_duration(mins: int) -> str:
    h, m = divmod(mins, 60)
    return f"{h}h{m:02d}m"


def print_table(itins: list[Itinerary], top: int = 20) -> None:
    console = Console()
    table = Table(title=f"Top {min(top, len(itins))} itineraries", show_lines=False)
    table.add_column("#", justify="right", style="dim")
    table.add_column("Route")
    table.add_column("Depart")
    table.add_column("Return / Arrive")
    table.add_column("Stops", justify="right")
    table.add_column("Duration", justify="right")
    table.add_column("Price", justify="right", style="bold green")
    table.add_column("Provider")
    table.add_column("Notes")

    for i, it in enumerate(itins[:top], 1):
        notes = []
        if it.is_split_ticket:
            notes.append("split-ticket")
        if it.score is not None:
            notes.append(f"score {it.score:.0f}")
        table.add_row(
            str(i),
            f"{it.origin} -> {it.destination}",
            it.depart.strftime("%Y-%m-%d %H:%M"),
            it.arrive.strftime("%Y-%m-%d %H:%M"),
            str(it.stops),
            _fmt_duration(it.total_duration_min),
            f"{it.price:.0f} {it.currency}",
            it.provider,
            ", ".join(notes),
        )
    console.print(table)


def write_csv(itins: list[Itinerary], path: str | Path) -> None:
    with Path(path).open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["origin", "destination", "depart", "arrive", "stops",
                    "duration_min", "price", "currency", "provider",
                    "is_split_ticket", "score", "booking_url"])
        for it in itins:
            w.writerow([
                it.origin, it.destination,
                it.depart.isoformat(), it.arrive.isoformat(),
                it.stops, it.total_duration_min, it.price, it.currency,
                it.provider, it.is_split_ticket, it.score, it.booking_url or "",
            ])


def write_json(itins: list[Itinerary], path: str | Path) -> None:
    rows = []
    for it in itins:
        d = asdict(it)
        d["depart"] = it.depart.isoformat()
        d["arrive"] = it.arrive.isoformat()
        d["fetched_at"] = it.fetched_at.isoformat()
        for leg in d["legs"]:
            leg["depart"] = leg["depart"].isoformat() if hasattr(leg["depart"], "isoformat") else leg["depart"]
            leg["arrive"] = leg["arrive"].isoformat() if hasattr(leg["arrive"], "isoformat") else leg["arrive"]
        rows.append(d)
    Path(path).write_text(json.dumps(rows, indent=2, default=str))
