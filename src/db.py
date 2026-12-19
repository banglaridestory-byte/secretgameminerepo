import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional
from .config import DB_PATH


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS analyses (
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
                created_by TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_analyses_symbol ON analyses(symbol)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_analyses_created_at ON analyses(created_at DESC)")
        conn.commit()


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
) -> int:
    init_db()
    created_at = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO analyses (
                symbol, timeframe_summary, bias, entry, stop_loss, take_profit,
                confidence, analysis_json, analysis_markdown, created_at, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                symbol,
                timeframe_summary,
                bias,
                entry,
                stop_loss,
                take_profit,
                confidence,
                json.dumps(analysis_json),
                analysis_markdown,
                created_at,
                created_by,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def list_analyses(limit: int = 50, symbol: Optional[str] = None) -> list[dict[str, Any]]:
    init_db()
    with _connect() as conn:
        if symbol:
            rows = conn.execute(
                "SELECT * FROM analyses WHERE symbol = ? ORDER BY id DESC LIMIT ?",
                (symbol.upper(), limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM analyses ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return [dict(r) for r in rows]


def get_analysis(analysis_id: int) -> Optional[dict[str, Any]]:
    init_db()
    with _connect() as conn:
        row = conn.execute("SELECT * FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
    return dict(row) if row else None
