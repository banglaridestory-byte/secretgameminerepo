"""Vercel Cron target for /api/cron/tick.

This function imports the same FastAPI app, so the /api/cron/tick route in
src/main.py handles authentication and the auto-run cycle.
"""
from src.main import app

__all__ = ["app"]
