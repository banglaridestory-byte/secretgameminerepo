"""Storage facade: MongoDB Atlas when configured, SQLite as a local fallback."""

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional

from . import mongo_store
from .config import mask_uri, save_mongodb_uri

DEFAULT_SETTINGS: dict[str, Any] = {
    "auto_run_enabled": False,
    "auto_interval_minutes": 3,
    "auto_symbols": ["XAUUSD", "BTCUSD"],
    "notify_enabled": False,
    "notify_mode": "signals",
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "notify_min_confidence": "Low",
}


def _mongo() -> bool:
    return mongo_store.available()


def _connect() -> sqlite3.Connection:
    from .config import DB_PATH

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(value: Any, fallback: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value or "")
    except Exception:
        return fallback


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db() -> None:
    if _mongo():
        mongo_store.init()
        return
    with _connect() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                timeframe_summary TEXT,
                bias TEXT,
                entry TEXT,
                stop_loss TEXT,
                take_profit TEXT,
                confidence TEXT,
                analysis_json TEXT NOT NULL,
                analysis_markdown TEXT NOT NULL,
                created_at TEXT NOT NULL,
                created_by TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'manual',
                telegram_sent INTEGER NOT NULL DEFAULT 0
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_analyses_symbol ON analyses(symbol)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_analyses_created_at ON analyses(created_at DESC)")
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                analysis_id INTEGER,
                symbol TEXT NOT NULL,
                direction TEXT,
                confidence TEXT,
                risk_reward TEXT,
                entry TEXT,
                stop_loss TEXT,
                take_profit TEXT,
                source TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                realized_r REAL,
                outcome_notes TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_signals_symbol ON signals(symbol)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_signals_status ON signals(status)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                ok INTEGER NOT NULL,
                detail TEXT,
                message_preview TEXT,
                sent_at TEXT NOT NULL
            )"""
        )
        conn.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.commit()


# --- analyses ---------------------------------------------------------------

def save_analysis(
    *,
    symbol: str,
    timeframe_summary: str,
    bias: str,
    entry: str,
    stop_loss: str,
    take_profit: str,
    confidence: str,
    analysis_json: dict[str, Any],
    analysis_markdown: str,
    created_by: str,
    source: str = "manual",
    telegram_sent: bool = False,
) -> int:
    init_db()
    record = {
        "symbol": symbol,
        "timeframe_summary": timeframe_summary,
        "bias": bias,
        "entry": entry,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "confidence": confidence,
        "analysis_json": analysis_json,
        "analysis_markdown": analysis_markdown,
        "created_at": utcnow(),
        "created_by": created_by,
        "source": source,
        "telegram_sent": bool(telegram_sent),
    }
    if _mongo():
        return mongo_store.save_analysis(record)
    with _connect() as conn:
        cur = conn.execute(
            """INSERT INTO analyses (
                symbol, timeframe_summary, bias, entry, stop_loss, take_profit,
                confidence, analysis_json, analysis_markdown, created_at,
                created_by, source, telegram_sent
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                record["symbol"], record["timeframe_summary"], record["bias"],
                record["entry"], record["stop_loss"], record["take_profit"],
                record["confidence"], _json(record["analysis_json"]),
                record["analysis_markdown"], record["created_at"],
                record["created_by"], source, int(bool(telegram_sent)),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def _normalize_analysis(row: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not row:
        return None
    item = dict(row)
    item["analysis_json"] = _json(item.get("analysis_json") or {})
    if isinstance(item.get("telegram_sent"), bool):
        item["telegram_sent"] = int(item["telegram_sent"])
    return item


def list_analyses(limit: int = 50, symbol: Optional[str] = None) -> list[dict[str, Any]]:
    init_db()
    if _mongo():
        return [_normalize_analysis(r) for r in mongo_store.list_analyses(limit, symbol)]
    with _connect() as conn:
        if symbol:
            rows = conn.execute(
                "SELECT * FROM analyses WHERE symbol = ? ORDER BY id DESC LIMIT ?",
                (symbol.upper(), limit),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM analyses ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_normalize_analysis(dict(r)) for r in rows]


def get_analysis(analysis_id: int) -> Optional[dict[str, Any]]:
    init_db()
    if _mongo():
        return _normalize_analysis(mongo_store.get_analysis(analysis_id))
    with _connect() as conn:
        row = conn.execute("SELECT * FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
    return _normalize_analysis(dict(row)) if row else None


# --- settings ---------------------------------------------------------------

def get_settings() -> dict[str, Any]:
    init_db()
    if _mongo():
        stored = mongo_store.get_settings()
    else:
        with _connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'app'").fetchone()
        stored = _loads(row["value"] if row else "{}", {})
    settings = dict(DEFAULT_SETTINGS)
    settings.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
    return settings


def save_settings(values: dict[str, Any]) -> dict[str, Any]:
    init_db()
    clean = {k: v for k, v in values.items() if k in DEFAULT_SETTINGS}
    if _mongo():
        return get_settings_from(mongo_store.save_settings(clean))
    with _connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = 'app'").fetchone()
        merged = _loads(row["value"] if row else "{}", {})
        merged.update({k: v for k, v in clean.items() if v != "__KEEP__"})
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('app', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (_json(merged),),
        )
        conn.commit()
    return get_settings()


def get_settings_from(stored: dict[str, Any]) -> dict[str, Any]:
    settings = dict(DEFAULT_SETTINGS)
    settings.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
    return settings


# --- signals ----------------------------------------------------------------

def create_signal(
    *,
    analysis_id: int,
    symbol: str,
    direction: str,
    confidence: str,
    risk_reward: str,
    entry: str,
    stop_loss: str,
    take_profit: str,
    source: str,
) -> int:
    init_db()
    record = {
        "analysis_id": analysis_id, "symbol": symbol, "direction": direction,
        "confidence": confidence, "risk_reward": risk_reward, "entry": entry,
        "stop_loss": stop_loss, "take_profit": take_profit, "source": source,
        "status": "pending", "created_at": utcnow(),
    }
    if _mongo():
        return mongo_store.create_signal(record)
    with _connect() as conn:
        cur = conn.execute(
            """INSERT INTO signals (
                analysis_id, symbol, direction, confidence, risk_reward, entry,
                stop_loss, take_profit, source, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
            (
                analysis_id, symbol, direction, confidence, risk_reward, entry,
                stop_loss, take_profit, source, record["created_at"],
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def list_signals(limit: int = 100, symbol: Optional[str] = None, status: Optional[str] = None) -> list[dict[str, Any]]:
    init_db()
    if _mongo():
        return mongo_store.list_signals(limit, symbol, status)
    with _connect() as conn:
        sql = "SELECT * FROM signals WHERE 1=1"
        args: list[Any] = []
        if symbol:
            sql += " AND symbol = ?"
            args.append(symbol.upper())
        if status and status != "all":
            sql += " AND status = ?"
            args.append(status)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        rows = conn.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def get_signal(signal_id: int) -> Optional[dict[str, Any]]:
    init_db()
    if _mongo():
        return mongo_store.get_signal(signal_id)
    with _connect() as conn:
        row = conn.execute("SELECT * FROM signals WHERE id = ?", (signal_id,)).fetchone()
    return dict(row) if row else None


def update_signal(signal_id: int, values: dict[str, Any]) -> Optional[dict[str, Any]]:
    init_db()
    payload = {k: v for k, v in values.items() if k in {"status", "realized_r", "outcome_notes"}}
    payload["updated_at"] = utcnow()
    if _mongo():
        return mongo_store.update_signal(signal_id, payload)
    with _connect() as conn:
        row = conn.execute("SELECT * FROM signals WHERE id = ?", (signal_id,)).fetchone()
        if not row:
            return None
        merged = dict(row)
        merged.update(payload)
        conn.execute(
            """UPDATE signals SET status = ?, realized_r = ?, outcome_notes = ?, updated_at = ?
               WHERE id = ?""",
            (
                merged.get("status", "pending"), merged.get("realized_r"),
                merged.get("outcome_notes", ""), payload["updated_at"], signal_id,
            ),
        )
        conn.commit()
    return get_signal(signal_id)


# --- notifications / scheduler state ---------------------------------------

def log_notification(symbol: str, ok: bool, detail: str, message_preview: str = "") -> None:
    init_db()
    record = {
        "symbol": symbol, "ok": bool(ok), "detail": detail[:500],
        "message_preview": message_preview[:300], "sent_at": utcnow(),
    }
    if _mongo():
        mongo_store.log_notification(record)
        return
    with _connect() as conn:
        conn.execute(
            "INSERT INTO notifications (symbol, ok, detail, message_preview, sent_at) VALUES (?, ?, ?, ?, ?)",
            (symbol, int(ok), detail[:500], message_preview[:300], record["sent_at"]),
        )
        conn.commit()


def list_notifications(limit: int = 50) -> list[dict[str, Any]]:
    init_db()
    if _mongo():
        return mongo_store.list_notifications(limit)
    with _connect() as conn:
        rows = conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_state(key: str) -> dict[str, Any]:
    init_db()
    if _mongo():
        return mongo_store.get_state(key)
    with _connect() as conn:
        row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return _loads(row["value"] if row else "{}", {})


def set_state(key: str, values: dict[str, Any]) -> dict[str, Any]:
    init_db()
    payload = dict(values)
    payload["updated_at"] = utcnow()
    if _mongo():
        return mongo_store.set_state(key, values)
    with _connect() as conn:
        row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        merged = _loads(row["value"] if row else "{}", {})
        merged.update(payload)
        conn.execute(
            "INSERT INTO state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, _json(merged)),
        )
        conn.commit()
    return merged


def signal_stats() -> dict[str, Any]:
    init_db()
    if _mongo():
        return mongo_store.signal_stats()
    signals = list_signals(limit=5000)
    resolved = [s for s in signals if s.get("status") in {"win", "loss", "breakeven"}]
    wins = [s for s in resolved if s.get("status") == "win"]
    r_values = []
    for s in resolved:
        try:
            r_values.append(float(s.get("realized_r") or 0))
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


# --- database configuration -------------------------------------------------

def storage_status() -> dict[str, Any]:
    from .config import get_mongodb_uri

    uri = get_mongodb_uri()
    status: dict[str, Any] = {
        "backend": "mongodb" if uri else "sqlite",
        "mongo_configured": bool(uri),
        "uri_masked": mask_uri(uri),
        "mongo": None,
    }
    if uri:
        status["mongo"] = mongo_store.ping()
    return status


def set_mongodb_uri(uri: str) -> dict[str, Any]:
    uri = (uri or "").strip()
    if uri and not (uri.startswith("mongodb://") or uri.startswith("mongodb+srv://")):
        raise ValueError("URI must start with mongodb:// or mongodb+srv://")
    save_mongodb_uri(uri)
    mongo_store.reset()
    try:
        init_db()
    except Exception:
        pass  # storage_status() reports the connection failure to the caller
    return storage_status()
