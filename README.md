# flight-deal-finder

An AI-agent-style flight search engine that finds the cheapest air travel across
**multiple origins**, **multiple destinations**, and a **date window** — including
the re-routing tricks that take a human days to work through manually (nearby
airports, split-ticket one-ways, multi-provider comparison, price history).

It is **not** a thin wrapper around one API. It fans out queries across multiple
providers, expands routes through nearby airports, sweeps the date window, stitches
separate one-ways into round trips, dedupes, scores, and persists results so you
can monitor over days or weeks.

---

## What it does

Given a config like:

```yaml
origins:        [JFK, EWR, BOS]   # or just ["NYC"] — nearby expansion handles the rest
destinations:   [LON, PAR, FRA, IST]
depart_window:  [2026-08-01, 2026-08-15]
return_window:  [2026-08-18, 2026-09-02]
trip_length:    [10, 18]          # min/max nights
passengers:     1
cabin:          economy
max_stops:      2
currency:       USD
```

it will:

1. **Expand airports** — adds nearby airports (LGA, SWF for NYC; LGW/STN for LON; etc.).
2. **Sweep the date window** — every depart/return combination matching `trip_length`.
3. **Fan out across providers** in parallel — Kiwi Tequila (multi-city + nomad),
   Google Flights scraper, Amadeus self-service.
4. **Stitch split tickets** — searches outbound and return separately as one-ways,
   then re-pairs them; often beats round-trip pricing.
5. **Dedupe + score** — same itinerary from multiple providers collapses to the
   cheapest; ranking factors in price, total duration, stops, and layover quality.
6. **Persist to SQLite** — every query result is written with a timestamp, so you
   can `flightfinder watch` on a schedule and see price history / get alerted on drops.

---

## Install

```bash
git clone <this repo>
cd flight-deal-finder
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp config.example.yaml config.yaml
```

Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item config.example.yaml config.yaml
```

### API keys (optional — providers degrade gracefully)

Set whichever you have. The orchestrator skips providers without credentials.

```bash
export KIWI_API_KEY=...           # https://tequila.kiwi.com/portal/login
export AMADEUS_CLIENT_ID=...      # https://developers.amadeus.com
export AMADEUS_CLIENT_SECRET=...
# Google Flights uses fast-flights, no key required
```

## Destination presets

Use one of these code lists as the `destinations:` value in `config.yaml`, then run
`python -m flightfinder search --config config.yaml --top 20`.

| Trip focus | Destination codes |
|---|---|
| Big European hubs | `LON, PAR, FRA, AMS, MAD, BCN, LIS, DUB, ZRH, VIE` |
| Western Europe | `LON, PAR, AMS, BRU, DUB, ZRH, GVA, LUX` |
| Iberia | `MAD, BCN, LIS, OPO, AGP, PMI` |
| Nordics | `CPH, ARN, OSL, HEL, KEF` |
| Central and Eastern Europe | `BER, MUC, PRG, BUD, WAW, KRK, VIE` |
| Greece, Balkans, Turkey | `ATH, SKG, IST, SAW, BEG, ZAG, SPU, DBV` |
| Italy major airports | `FCO, MXP, BGY, NAP, CTA, VCE, BLQ, LIN, PMO, BRI, PSA, CAG, TRN, OLB, VRN, CIA, FLR, BDS, TSF, SUF, AHO, TRS, GOA, PSR, TPS, REG, PEG, AOI` |

Example:

```yaml
destinations: [FCO, MXP, BGY, NAP, CTA, VCE, BLQ, LIN, PMO, BRI]
```

Italy major-airport breakdown:

| Area | Airports |
|---|---|
| Rome | `FCO`, `CIA` |
| Milan and Bergamo | `MXP`, `LIN`, `BGY` |
| Venice and Treviso | `VCE`, `TSF` |
| Naples | `NAP` |
| Bologna | `BLQ` |
| Sicily | `CTA`, `PMO`, `TPS` |
| Puglia | `BRI`, `BDS` |
| Tuscany | `PSA`, `FLR` |
| Sardinia | `CAG`, `OLB`, `AHO` |
| Piedmont | `TRN` |
| Veneto | `VRN` |
| Calabria | `SUF`, `REG` |
| Friuli-Venezia Giulia | `TRS` |
| Liguria | `GOA` |
| Abruzzo | `PSR` |
| Umbria | `PEG` |
| Marche | `AOI` |

---

## Usage

```bash
# one-shot search
python -m flightfinder search --config config.yaml --top 20

# write CSV
python -m flightfinder search --config config.yaml --out results.csv

# watch mode — repeats every N hours, persists history, alerts on price drops
python -m flightfinder watch --config config.yaml --interval-hours 6 --drop-threshold 0.10

# price history for a route
python -m flightfinder history JFK LHR --days 30
```

### Schedule it (cron, GitHub Actions, etc.)

```cron
0 */6 * * * cd /path/to/flight-deal-finder && .venv/bin/flightfinder watch --config config.yaml
```

---

## Project layout

```
flight-deal-finder/
├── flightfinder/
│   ├── cli.py                # Typer CLI
│   ├── config.py             # YAML loader + validation
│   ├── search.py             # orchestrator: fan-out, dedupe, score
│   ├── routing.py            # nearby airports, date sweep, split-ticket stitching
│   ├── scoring.py            # cost+duration+stops ranking
│   ├── cache.py              # SQLite price history
│   ├── output.py             # table / CSV / JSON
│   ├── models.py             # Itinerary / Leg / Offer dataclasses
│   └── providers/
│       ├── base.py
│       ├── kiwi.py
│       ├── google.py
│       └── amadeus.py
├── data/
│   └── airports.csv          # IATA codes + lat/lon + city + country
├── examples/
│   └── nyc_to_east_asia.yaml
├── config.example.yaml
├── requirements.txt
└── README.md
```

---

## Why this beats DIY Skyscanner-watching

| What a human does | What this does |
|---|---|
| Open Skyscanner / Google Flights / Kiwi tabs, search each pair | One config, all providers in parallel |
| Check nearby airports one by one | Auto-expansion via lat/lon proximity |
| Re-run searches every few days, compare mentally | SQLite price history + drop alerts |
| Try splitting outbound and return as one-ways | Built-in split-ticket stitching |
| Eyeball whether a 2h layover is worth $80 | Configurable scoring weights |

---

## Caveats

- Google Flights provider uses an unofficial scraper (`fast-flights`); it can break
  if Google changes their protobuf. Pin the version.
- Kiwi Tequila API requires a free affiliate account; their nomad endpoint is what
  makes true multi-origin/multi-destination search efficient.
- Hidden-city ticketing (book A→B→C, walk off at B) is supported as an opt-in flag
  but airlines may penalize you. Use at your own risk.
- This is a research/personal-use tool. Don't hammer providers — respect rate limits.

## License

MIT
