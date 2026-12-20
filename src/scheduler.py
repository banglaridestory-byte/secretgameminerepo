"""Auto-run engine.

On Vercel, a one-minute cron calls /api/cron/tick and this module decides
whether the configured 3 or 5 minute interval is due. Locally, the same logic
runs in a lightweight asyncio loop.
"""

import asyncio
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

from . import db
from .agent import analyze_symbol, analysis_to_markdown
from .config import LOCAL_SCHEDULER, MAX_AUTO_SYMBOLS
from .telegram import notify_analysis
from .twelve_data import fetch_twelve_data_snapshot

_lock = asyncio.Lock()
_local_task: asyncio.Task | None = None


def clean_symbol(value: Any) -> str | None:
    symbol = str(value or "").strip().upper()
    if not symbol or len(symbol) > 20:
        return None
    if not re.fullmatch(r"[A-Z0-9.:_/-]+", symbol):
        return None
    return symbol


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tf_summary(analysis: dict[str, Any]) -> str:
    tf = analysis.get("timeframe_summary") or {}
    return " | ".join(f"{k}:{tf.get(k, '')}" for k in ["D1", "H4", "H1", "M15", "M5", "M3"])


async def run_one_symbol(symbol: str, settings: dict[str, Any], source: str = "auto") -> dict[str, Any]:
    snapshot = await fetch_twelve_data_snapshot(symbol, force=True)
    if not snapshot.get("ok") or not snapshot.get("data"):
        detail = snapshot.get("error") or "No usable candle data"
        raise RuntimeError(f"Market data unavailable: {detail}")

    analysis = await analyze_symbol(symbol, snapshot)
    markdown = analysis_to_markdown(analysis)
    setup = analysis.get("setup") or {}
    tps = setup.get("take_profit") or []
    tp_text = " | ".join(str(t) for t in tps) if isinstance(tps, list) else str(tps)
    verification = analysis.get("verification") or {}

    analysis_id = db.save_analysis(
        symbol=symbol,
        timeframe_summary=_tf_summary(analysis),
        bias=str(analysis.get("bias", "")),
        entry=str(setup.get("entry_zone", "")),
        stop_loss=str(setup.get("stop_loss", "")),
        take_profit=tp_text,
        confidence=str(analysis.get("confidence", "")),
        analysis_json=analysis,
        analysis_markdown=markdown,
        created_by=str(settings.get("auto_owner") or "scheduler"),
        source=source,
    )

    signal_id = None
    direction = str(setup.get("direction") or "No Trade")
    if direction.lower() not in {"no trade", "n/a", "none", ""} and verification.get("status") != "REJECT":
        signal_id = db.create_signal(
            analysis_id=analysis_id,
            symbol=symbol,
            direction=direction,
            confidence=str(analysis.get("confidence", "")),
            risk_reward=str(setup.get("risk_reward", "")),
            entry=str(setup.get("entry_zone", "")),
            stop_loss=str(setup.get("stop_loss", "")),
            take_profit=tp_text,
            source=source,
        )

    notification = await notify_analysis(settings, analysis, symbol, source, analysis_id)
    db.log_notification(
        symbol,
        bool(notification.get("ok")),
        str(notification.get("detail", ""))[:500],
        str(notification.get("message", ""))[:300],
    )

    return {
        "symbol": symbol,
        "analysis_id": analysis_id,
        "signal_id": signal_id,
        "direction": direction,
        "confidence": analysis.get("confidence"),
        "verification": verification.get("status"),
        "telegram": {
            "attempted": bool(notification.get("attempted")),
            "ok": bool(notification.get("ok")),
            "detail": notification.get("detail"),
        },
    }


async def run_auto_cycle(
    *, force: bool = False, symbols: list[str] | None = None
) -> dict[str, Any]:
    """Run due symbols. `force` bypasses the interval and the enable switch."""
    settings = db.get_settings()
    if not force and not settings.get("auto_run_enabled"):
        return {"ran": False, "reason": "Auto-run is disabled"}

    state = db.get_state("auto")
    now = time.time()
    running_until = float(state.get("running_until") or 0)
    if running_until > now and not force:
        return {"ran": False, "reason": "Another auto-run is already in progress"}

    try:
        interval = int(settings.get("auto_interval_minutes") or 3)
    except (TypeError, ValueError):
        interval = 3
    interval = 3 if interval not in {3, 5} else interval

    if not force:
        last_raw = state.get("last_run_at")
        if last_raw:
            try:
                last = datetime.fromisoformat(str(last_raw).replace("Z", "+00:00")).timestamp()
                if now - last < interval * 60 - 15:
                    return {
                        "ran": False,
                        "reason": f"Not due (every {interval} min)",
                        "next_in_seconds": max(0, int(interval * 60 - (now - last))),
                    }
            except Exception:
                pass

    selected = symbols if symbols is not None else list(settings.get("auto_symbols") or [])
    cleaned: list[str] = []
    for item in selected:
        sym = clean_symbol(item)
        if sym and sym not in cleaned:
            cleaned.append(sym)
    cleaned = cleaned[:MAX_AUTO_SYMBOLS]
    if not cleaned:
        return {"ran": False, "reason": "No valid symbols configured"}

    async with _lock:
        # Re-check after acquiring the lock so two callers cannot both run.
        state = db.get_state("auto")
        if float(state.get("running_until") or 0) > time.time() and not force:
            return {"ran": False, "reason": "Another auto-run is already in progress"}
        db.set_state("auto", {
            "last_run_at": _iso_now(),
            "running_until": time.time() + 180,
            "status": "running",
            "interval_minutes": interval,
            "last_symbols": cleaned,
        })

        results: list[dict[str, Any]] = []
        failures: list[dict[str, str]] = []
        for symbol in cleaned:
            try:
                results.append(await run_one_symbol(symbol, settings, "auto"))
            except Exception as exc:
                failures.append({"symbol": symbol, "error": str(exc)[:400]})

        summary = {
            "ran": True,
            "forced": bool(force),
            "interval_minutes": interval,
            "symbols": cleaned,
            "results": results,
            "failures": failures,
            "succeeded": len(results),
            "failed": len(failures),
            "finished_at": _iso_now(),
        }
        db.set_state("auto", {
            "last_finished_at": summary["finished_at"],
            "status": "idle",
            "running_until": 0,
            "last_result": {
                "succeeded": len(results),
                "failed": len(failures),
                "symbols": cleaned,
            },
            "runs_total": int(state.get("runs_total") or 0) + 1,
            "errors_total": int(state.get("errors_total") or 0) + len(failures),
            "last_error": failures[-1]["error"] if failures else None,
        })
        return summary


async def local_loop() -> None:
    while True:
        await asyncio.sleep(20)
        try:
            await run_auto_cycle()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            db.set_state("auto", {"last_error": str(exc)[:400]})


def start_local_scheduler() -> None:
    global _local_task
    if os.getenv("VERCEL") or not LOCAL_SCHEDULER or _local_task is not None:
        return
    _local_task = asyncio.create_task(local_loop())


def stop_local_scheduler() -> None:
    global _local_task
    if _local_task is not None:
        _local_task.cancel()
        _local_task = None
