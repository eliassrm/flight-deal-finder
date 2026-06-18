"""Typer CLI: search, watch, history."""
from __future__ import annotations

import logging
import time
from pathlib import Path

import typer
from rich.console import Console

from . import cache, output
from .config import load_config
from .search import SearchAborted, run_sync

app = typer.Typer(add_completion=False, help="Multi-origin/destination flight search agent.")
console = Console()


@app.callback()
def _setup(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s | %(message)s",
    )
    logging.getLogger("primp").setLevel(logging.DEBUG if verbose else logging.WARNING)


@app.command()
def search(
    config: Path = typer.Option(..., "--config", "-c", exists=True, dir_okay=False),
    top: int = typer.Option(20, "--top", "-n"),
    out: Path | None = typer.Option(None, "--out", "-o", help="CSV (.csv) or JSON (.json) output"),
) -> None:
    """Run a one-shot search and print the top results."""
    cfg = load_config(config)
    try:
        itins = run_sync(cfg)
    except SearchAborted as e:
        console.print(f"[red]search aborted:[/red] {e}")
        raise typer.Exit(1) from e
    output.print_table(itins, top=top)
    if out is not None:
        if out.suffix == ".csv":
            output.write_csv(itins, out)
        elif out.suffix == ".json":
            output.write_json(itins, out)
        else:
            raise typer.BadParameter("--out must end in .csv or .json")
        console.print(f"[dim]wrote {len(itins)} itineraries to {out}[/dim]")


@app.command()
def watch(
    config: Path = typer.Option(..., "--config", "-c", exists=True, dir_okay=False),
    interval_hours: int = typer.Option(None, "--interval-hours"),
    drop_threshold: float = typer.Option(None, "--drop-threshold"),
    once: bool = typer.Option(False, "--once", help="Run a single iteration then exit (for cron)."),
) -> None:
    """Loop: search, persist, alert on price drops vs recent history."""
    cfg = load_config(config)
    iv = interval_hours if interval_hours is not None else cfg.watch.interval_hours
    th = drop_threshold if drop_threshold is not None else cfg.watch.drop_threshold

    while True:
        try:
            itins = run_sync(cfg)
        except SearchAborted as e:
            console.print(f"[red]search aborted:[/red] {e}")
            raise typer.Exit(1) from e
        output.print_table(itins, top=10)
        drops = cache.price_drops(threshold=th, lookback_days=7)
        if drops:
            console.print(f"[bold yellow]PRICE DROPS ({len(drops)}):[/bold yellow]")
            for d in drops[:10]:
                console.print(
                    f"  {d['origin']}->{d['destination']} {d['depart_date']}  "
                    f"now {d['latest_min']:.0f} vs avg {d['avg_prev']:.0f}"
                )
            # TODO: post to cfg.watch.alert_webhook if set
        if once:
            return
        console.print(f"[dim]sleeping {iv}h...[/dim]")
        time.sleep(iv * 3600)


@app.command()
def history(
    origin: str = typer.Argument(...),
    destination: str = typer.Argument(...),
    days: int = typer.Option(30, "--days"),
) -> None:
    """Show price history for a route."""
    rows = cache.history(origin, destination, days=days)
    if not rows:
        console.print(f"[dim]no history yet for {origin.upper()}->{destination.upper()}[/dim]")
        return
    console.print(f"[bold]{origin.upper()} -> {destination.upper()}[/bold] (last {days}d)")
    for r in rows[:50]:
        console.print(
            f"  depart {r['depart_date']}  min ${r['min_price']:.0f}  "
            f"avg ${r['avg_price']:.0f}  seen {r['fetched_at']}"
        )


if __name__ == "__main__":
    app()
