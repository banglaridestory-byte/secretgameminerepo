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

# Twelve Data has no native 3min interval; M3 is aggregated from 1min candles.
TIMEFRAMES = [
    ("D1", "1day", 40),
    ("H4", "4h", 50),
    ("H1", "1h", 60),
    ("M15", "15min", 60),
    ("M5", "5min", 60),
    ("M1", "1min", 90),
]
REQUIRED_TIMEFRAMES = {"D1", "H4", "H1", "M15", "M5"}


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


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def aggregate_m3(candles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build true 3-minute OHLCV candles from a descending 1-minute series."""
    buckets: dict[str, dict[str, Any]] = {}
    for candle in candles:
        stamp = str(candle.get("datetime") or "")
        try:
            dt = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        bucket_minute = (dt.minute // 3) * 3
        key = dt.replace(minute=bucket_minute, second=0).strftime("%Y-%m-%d %H:%M:%S")
        item = buckets.setdefault(key, {
            "datetime": key,
            "open": candle.get("open"),
            "high": candle.get("high"),
            "low": candle.get("low"),
            "close": candle.get("close"),
            "volume": candle.get("volume"),
            "_high": -float("inf"),
            "_low": float("inf"),
            "_volume": 0.0,
            "_first": "",
            "_last": "",
        })
        if not item["_first"] or stamp < item["_first"]:
            item["open"] = candle.get("open")
            item["_first"] = stamp
        if not item["_last"] or stamp > item["_last"]:
            item["close"] = candle.get("close")
            item["_last"] = stamp
        item["_high"] = max(item["_high"], _number(candle.get("high")))
        item["_low"] = min(item["_low"], _number(candle.get("low")))
        item["_volume"] += _number(candle.get("volume"))
        item["high"] = str(item["_high"]) if item["_high"] != -float("inf") else candle.get("high")
        item["low"] = str(item["_low"]) if item["_low"] != float("inf") else candle.get("low")
        item["volume"] = str(int(item["_volume"]))

    out = []
    for key in sorted(buckets, reverse=True):
        item = buckets[key]
        out.append({k: v for k, v in item.items() if not k.startswith("_")})
    return out


async def fetch_twelve_data_snapshot(symbol: str, *, force: bool = False) -> dict[str, Any]:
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
            "note": "Running without live Twelve Data snapshot.",
        }

    cache_key = f"{td_symbol}:MTF6"
    now = time.time()
    if not force and cache_key in _CACHE:
        exp, cached = _CACHE[cache_key]
        if now < exp:
            return cached

    data_map: dict[str, Any] = {}
    errors: list[str] = []

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            tasks = [
                _fetch_series(client, td_symbol, tf_api, size)
                for _, tf_api, size in TIMEFRAMES
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)

        for (label, tf_api, _), res in zip(TIMEFRAMES, results):
            if isinstance(res, Exception):
                errors.append(f"{label} ({tf_api}): {res}")
                continue
            candles = res.get("values") or []
            if not candles:
                errors.append(f"{label}: Twelve Data returned no candles")
                continue
            data_map[label] = {
                "interval": tf_api,
                "meta": res.get("meta", {}),
                "latest": candles[0],
                "candles": candles[:30],
            }

        m1 = (data_map.get("M1") or {}).get("candles") or []
        m3 = aggregate_m3(m1)
        if m3:
            data_map["M3"] = {
                "interval": "3min (aggregated from 1min)",
                "meta": {"symbol": td_symbol, "interval": "3min", "derived": True},
                "latest": m3[0],
                "candles": m3[:30],
            }
        else:
            errors.append("M3: could not aggregate from 1min candles")

        missing = REQUIRED_TIMEFRAMES - set(data_map)
        snapshot = {
            "ok": not missing,
            "provider": "twelve_data",
            "symbol": symbol,
            "td_symbol": td_symbol,
            "fetched_at": fetched_at,
            "tools": [f"twelve_data.time_series.{tf[1]}" for tf in TIMEFRAMES],
            "data": data_map,
            "entry_timeframes": ["M5", "M3", "M15"],
            "error": "; ".join(errors) if errors else None,
            "note": "Live MTF OHLCV from Twelve Data. M3 is derived from 1min candles; M5 is native.",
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
