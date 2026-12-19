import time
from typing import Any
import httpx
from src.config import settings

_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


async def fetch_time_series(
    symbol: str,
    interval: str | None = None,
    outputsize: int = 50,
) -> dict[str, Any]:
    if not settings.TWELVE_DATA_API_KEY:
        raise ValueError("TWELVE_DATA_API_KEY is not set")

    tf = interval or settings.DEFAULT_INTERVAL
    cache_key = f"{symbol.upper()}:{tf}:{outputsize}"
    now = time.time()

    if cache_key in _CACHE:
        expires_at, payload = _CACHE[cache_key]
        if now < expires_at:
            return payload

    params = {
        "symbol": symbol.upper(),
        "interval": tf,
        "outputsize": outputsize,
        "apikey": settings.TWELVE_DATA_API_KEY,
    }

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(f"{settings.TWELVE_DATA_BASE_URL}/time_series", params=params)
        resp.raise_for_status()
        data = resp.json()

    if isinstance(data, dict) and data.get("status") == "error":
        raise RuntimeError(data.get("message", "Twelve Data API error"))

    _CACHE[cache_key] = (now + settings.CACHE_TTL_SECONDS, data)
    return data


async def fetch_price(symbol: str) -> dict[str, Any]:
    if not settings.TWELVE_DATA_API_KEY:
        raise ValueError("TWELVE_DATA_API_KEY is not set")

    params = {
        "symbol": symbol.upper(),
        "apikey": settings.TWELVE_DATA_API_KEY,
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{settings.TWELVE_DATA_BASE_URL}/price", params=params)
        resp.raise_for_status()
        return resp.json()
