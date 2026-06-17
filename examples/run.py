"""Programmatic entry point — same thing the CLI does, but from Python."""
from flightfinder.config import load_config
from flightfinder.output import print_table
from flightfinder.search import run_sync


if __name__ == "__main__":
    cfg = load_config("examples/nyc_to_east_asia.yaml")
    itins = run_sync(cfg)
    print_table(itins, top=20)
