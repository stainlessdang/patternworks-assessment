"""Vercel's entry point for the API: every /api/* request is rewritten here (vercel.json), and the
FastAPI app routes it by its original path. The web app is served as static files, not from here."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.app import app  # noqa: E402,F401
