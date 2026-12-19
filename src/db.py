import json
import sqlite3
from pathlib import Path
from src.config import settings


def _connect() -> sqlite3.Connection:
    db_file = Path(settings.DB_PATH)
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            interval_tf TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    return conn


def save_analysis(symbol: str, interval_tf: str, summary: dict) -> int:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO analyses (symbol, interval_tf, summary_json) VALUES (?, ?, ?)",
            (symbol.upper(), interval_tf, json.dumps(summary)),
        )
        conn.commit()
        return int(cur.lastrowid)


def list_analyses(limit: int = 20) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, symbol, interval_tf, summary_json, created_at FROM analyses ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "id": r[0],
            "symbol": r[1],
            "interval": r[2],
            "summary": json.loads(r[3]),
            "created_at": r[4],
        }
        for r in rows
    ]
