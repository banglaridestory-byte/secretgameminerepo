import asyncio
import time
from datetime import datetime, timezone
from typing import Any
import httpx

from .config import TWELVE_DATA_API_KEY, TWELVE_DATA_BASE_URL, TWELVE_DATA_CACHE_TTL

_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

SYMBOL_MAP = {
    "XAUUSD": "XAU/USD",
    "XAGUSD": "XAG/USD",
    "BTCUSD": "BTC/USD",
    "ETHUSD": "ETH/USD",
    "EURUSD": "EUR/USD",
    "GBPUSD": "GBP/USD",
    "USDJPY": "USD/JPY",
    "USDCHF": "USD/CHF",
    "USDCAD": "USD/CAD",
    "AUDUSD": "AUD/USD",
    "NZDUSD": "NZD/USD",
    "USDCNH": "USD/CNH",
    "USDSEK": "USD/SEK",
    "OILUSD": "WTI/USD",
}


def normalize_symbol(symbol: str) -> str:
    s = symbol.strip().upper()
    if "/" in s:
        return s
    return SYMBOL_MAP.get(s, s)


async def _fetch_series(client: httpx.AsyncClient, td_symbol: str, interval: str, outputsize: int) -> dict[str, Any]:
    params = {
        "symbol": td_symbol,
        "interval": interval,
        "outputsize": outputsize,
        "apikey": TWELVE_DATA_API_KEY,
    }
    resp = await client.get(f"{TWELVE_DATA_BASE_URL}/time_series", params=params)
    if resp.status_code >= 400:
        raise RuntimeError(f"Twelve Data HTTP {resp.status_code}: {resp.text[:250]}")
    data = resp.json()
    if isinstance(data, dict) and data.get("status") == "error":
        raise RuntimeError(data.get("message", f"Twelve Data error for {interval}"))
    return data


async def fetch_twelve_data_snapshot(symbol: str) -> dict[str, Any]:
    fetched_at = datetime.now(timezone.utc).isoformat()
    td_symbol = normalize_symbol(symbol)

    if not TWELVE_DATA_API_KEY:
        return {
            "ok": False,
            "provider": "twelve_data",
            "symbol": symbol,
            "td_symbol": td_symbol,
            "fetched_at": fetched_at,
            "tools": [],
            "data": {},
            "error": "TWELVE_DATA_API_KEY is not configured",
            "note": "Running without live Twelve Data snapshot; LLM will note missing market data.",
        }

    cache_key = f"{td_symbol}:MTF"
    now = time.time()
    if cache_key in _CACHE:
        exp, cached = _CACHE[cache_key]
        if now < exp:
            return cached

    timeframes = [("D1", "1day", 40), ("H4", "4h", 50), ("H1", "1h", 60), ("M15", "15min", 60)]
    data_map: dict[str, Any] = {}
    errors: list[str] = []

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            tasks = [_fetch_series(client, td_symbol, tf_api, size) for _, tf_api, size in timeframes]
            results = await asyncio.gather(*tasks, return_exceptions=True)

        for (label, tf_api, _), res in zip(timeframes, results):
            if isinstance(res, Exception):
                errors.append(f"{label} ({tf_api}): {res}")
            else:
                candles = res.get("values") or []
                if not candles:
                    errors.append(f"{label}: Twelve Data returned no candles")
                    continue
                data_map[label] = {
                    "interval": tf_api,
                    "meta": res.get("meta", {}),
                    "latest": candles[0] if candles else None,
                    "candles": candles[:25],
                }

        snapshot = {
            "ok": all(label in data_map for label, _, _ in timeframes),
            "provider": "twelve_data",
            "symbol": symbol,
            "td_symbol": td_symbol,
            "fetched_at": fetched_at,
            "tools": ["twelve_data.time_series.1day", "twelve_data.time_series.4h", "twelve_data.time_series.1h", "twelve_data.time_series.15min"],
            "data": data_map,
            "error": "; ".join(errors) if errors else None,
            "note": "Live multi-timeframe OHLCV fetched from Twelve Data API.",
        }
        if snapshot["ok"]:
            _CACHE[cache_key] = (now + TWELVE_DATA_CACHE_TTL, snapshot)
        return snapshot
    except Exception as exc:
        return {
            "ok": False,
            "provider": "twelve_data",
            "symbol": symbol,
            "td_symbol": td_symbol,
            "fetched_at": fetched_at,
            "tools": [],
            "data": {},
            "error": str(exc),
            "note": "Twelve Data fetch failed.",
        }
