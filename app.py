"""Vercel entrypoint: the FastAPI app from the src/ layout plus the web UI.

The UI is built by ``[tool.vercel.scripts] build`` (see pyproject.toml) into
web/dist, and served as low-priority routes: /api/* always wins.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from openline.api import app

app.frontend("/", directory="web/dist", check_dir=False)

__all__ = ["app"]
