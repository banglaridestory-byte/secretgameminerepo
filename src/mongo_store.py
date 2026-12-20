"""MongoDB Atlas storage layer.

All application state (analyses, settings, signals, notifications and
scheduler state) is stored in Atlas when MONGODB_URI is configured. The URI is
never written to source or returned to the browser.
"""

from datetime import datetime, timezone
from typing import Any, Optional

from .config import get_mongodb_uri, MONGODB_DB, MONGODB_TIMEOUT_MS

_client: Any = None
_client_uri: str = ""


def available() -> bool:
    return bool(get_mongodb_uri())


def reset() -> None:
    """Drop the cached client after the URI changes."""
    global _client, _client_uri
    if _client is not None:
        try:
            _client.close()
        except Exception:
            pass
    _client = None
    _client_uri = ""


def client() -> Any:
    global _client, _client_uri
    uri = get_mongodb_uri()
    if not uri:
        raise RuntimeError("MONGODB_URI is not configured")
    if _client is None or _client_uri != uri:
        from pymongo import MongoClient

        _client = MongoClient(
            uri,
            serverSelectionTimeoutMS=MONGODB_TIMEOUT_MS,
            maxPoolSize=10,
            minPoolSize=0,
            retryWrites=True,
            appname="smc-ict-trading-agent",
        )
        _client_uri = uri
    return _client


def database() -> Any:
    return client()[MONGODB_DB]


def ping() -> dict[str, Any]:
    try:
        client().admin.command("ping")
        return {"ok": True, "database": MONGODB_DB, "status": "connected"}
    except Exception as exc:
        return {"ok": False, "database": MONGODB_DB, "status": "unavailable", "error": str(exc)[:300]}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def init() -> None:
    db = database()
    db.analyses.create_index("id", unique=True)
    db.analyses.create_index([("created_at", -1)])
    db.analyses.create_index("symbol")
    db.signals.create_index("id", unique=True)
    db.signals.create_index("analysis_id", unique=True, sparse=True)
    db.signals.create_index([("created_at", -1)])
    db.notifications.create_index([("sent_at", -1)])
    db.settings.create_index("key", unique=True)
    db.state.create_index("key", unique=True)


def next_id(name: str) -> int:
    doc = database().counters.find_one_and_update(
        {"_id": name},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=True,
    )
    return int(doc["seq"])


def _clean(doc: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not doc:
        return None
    out = {k: v for k, v in doc.items() if k != "_id"}
    return out


def save_analysis(record: dict[str, Any]) -> int:
    db = database()
    analysis_id = next_id("analysis")
    record = dict(record)
    record["id"] = analysis_id
    record.setdefault("created_at", utcnow())
    db.analyses.insert_one(record)
    return analysis_id


def get_analysis(analysis_id: int) -> Optional[dict[str, Any]]:
    return _clean(database().analyses.find_one({"id": int(analysis_id)}))


def list_analyses(limit: int = 50, symbol: Optional[str] = None) -> list[dict[str, Any]]:
    query = {"symbol": symbol.upper()} if symbol else {}
    cursor = database().analyses.find(query, {"_id": 0}).sort("id", -1).limit(limit)
    return list(cursor)


def get_settings() -> dict[str, Any]:
    doc = database().settings.find_one({"key": "app"}, {"_id": 0}) or {}
    doc.pop("key", None)
    return doc


def save_settings(values: dict[str, Any]) -> dict[str, Any]:
    payload = {k: v for k, v in values.items() if v != "__KEEP__"}
    payload["updated_at"] = utcnow()
    database().settings.update_one({"key": "app"}, {"$set": payload}, upsert=True)
    return get_settings()


def create_signal(record: dict[str, Any]) -> int:
    db = database()
    signal_id = next_id("signal")
    record = dict(record)
    record["id"] = signal_id
    record.setdefault("created_at", utcnow())
    record.setdefault("status", "pending")
    db.signals.insert_one(record)
    return signal_id


def list_signals(limit: int = 100, symbol: Optional[str] = None, status: Optional[str] = None) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if symbol:
        query["symbol"] = symbol.upper()
    if status and status != "all":
        query["status"] = status
    cursor = database().signals.find(query, {"_id": 0}).sort("id", -1).limit(limit)
    return list(cursor)


def get_signal(signal_id: int) -> Optional[dict[str, Any]]:
    return _clean(database().signals.find_one({"id": int(signal_id)}))


def update_signal(signal_id: int, values: dict[str, Any]) -> Optional[dict[str, Any]]:
    payload = dict(values)
    payload["updated_at"] = utcnow()
    database().signals.update_one({"id": int(signal_id)}, {"$set": payload})
    return get_signal(signal_id)


def log_notification(record: dict[str, Any]) -> None:
    record = dict(record)
    record.setdefault("sent_at", utcnow())
    database().notifications.insert_one(record)


def list_notifications(limit: int = 50) -> list[dict[str, Any]]:
    return list(database().notifications.find({}, {"_id": 0}).sort("sent_at", -1).limit(limit))


def get_state(key: str) -> dict[str, Any]:
    doc = database().state.find_one({"key": key}, {"_id": 0}) or {}
    doc.pop("key", None)
    return doc


def set_state(key: str, values: dict[str, Any]) -> dict[str, Any]:
    payload = dict(values)
    payload["updated_at"] = utcnow()
    database().state.update_one({"key": key}, {"$set": payload}, upsert=True)
    return get_state(key)


def signal_stats() -> dict[str, Any]:
    signals = list(database().signals.find({}, {"_id": 0}))
    resolved = [s for s in signals if s.get("status") in {"win", "loss", "breakeven"}]
    wins = [s for s in resolved if s.get("status") == "win"]
    r_values = []
    for s in resolved:
        try:
            r_values.append(float(s.get("realized_r", 0) or 0))
        except (TypeError, ValueError):
            continue

    def tally(field: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for s in signals:
            key = str(s.get(field) or "Unknown")
            out[key] = out.get(key, 0) + 1
        return out

    return {
        "total": len(signals),
        "pending": len([s for s in signals if s.get("status") == "pending"]),
        "resolved": len(resolved),
        "wins": len(wins),
        "win_rate": round(100 * len(wins) / len(resolved), 1) if resolved else 0,
        "cumulative_r": round(sum(r_values), 2),
        "avg_r": round(sum(r_values) / len(r_values), 2) if r_values else 0,
        "by_status": tally("status"),
        "by_direction": tally("direction"),
        "by_symbol": tally("symbol"),
        "by_source": tally("source"),
        "by_confidence": tally("confidence"),
    }
