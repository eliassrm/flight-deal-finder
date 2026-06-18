from __future__ import annotations

import sys
from pathlib import Path

if __package__:
    from .cli import app
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from flightfinder.cli import app

if __name__ == "__main__":
    app()
