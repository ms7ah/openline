"""Vercel entrypoint: exposes the FastAPI app from the src/ layout."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from openline.api import app

__all__ = ["app"]
