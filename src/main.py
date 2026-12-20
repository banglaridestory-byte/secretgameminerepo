import json
import os
import secrets
from datetime import datetime
from typing import Any, Optional

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import db
from .agent import analyze_symbol, analysis_to_markdown
from .auth import get_user, verify_user
from .config import APP_SECRET, BASE_DIR, MAX_AUTO_SYMBOLS, CRON_SECRET
from .scheduler import clean_symbol, run_auto_cycle, start_local_scheduler, stop_local_scheduler
from .telegram import configured as telegram_configured, send_message
from .twelve_data import fetch_twelve_data_snapshot

app = FastAPI(title="SMC/ICT Trading Agent", docs_url=None, redoc_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=APP_SECRET,
    same_site="lax",
    https_only=bool(os.getenv("VERCEL")),
    max_age=60 * 60 * 12,
)

templates = Jinja2Templates(directory=str(BASE_DIR / "src" / "templates"))
static_dir = BASE_DIR / "src" / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.on_event("startup")
def on_startup() -> None:
    try: db.init_db()
    except Exception as exc: print(f"Storage initialization warning: {str(exc)[:300]}")
    start_local_scheduler()


@app.on_event("shutdown")
def on_shutdown() -> None:
    stop_local_scheduler()


def current_user(request: Request) -> Optional[dict]:
    username = request.session.get("user")
    return get_user(username) if username else None


def require_user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def fmt_ts(ts: str) -> str:
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return ts


templates.env.filters["fmtts"] = fmt_ts


def render(request: Request, name: str, context: dict[str, Any], status: int = 200):
    try: return templates.TemplateResponse(request, name, context, status_code=status)
    except TypeError: return templates.TemplateResponse(name, context, status_code=status)


def public_settings() -> dict[str, Any]:
    settings = db.get_settings()
    token = str(settings.get("telegram_bot_token") or "")
    settings["telegram_bot_token"] = "__KEEP__" if token else ""
    settings["telegram_bot_token_set"] = bool(token)
    settings["telegram_configured"] = telegram_configured(settings)
    settings["max_auto_symbols"] = MAX_AUTO_SYMBOLS
    return settings


def _clean_symbols(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    out: list[str] = []
    for value in values:
        symbol = clean_symbol(value)
        if symbol and symbol not in out and len(out) < MAX_AUTO_SYMBOLS:
            out.append(symbol)
    return out


def _parse_analysis(analysis: dict[str, Any]) -> tuple[str, str, str, str, str]:
    setup = analysis.get("setup") or {}
    tps = setup.get("take_profit") or []
    tp_text = " | ".join(str(t) for t in tps) if isinstance(tps, list) else str(tps)
    tf = analysis.get("timeframe_summary") or {}
    summary = " | ".join(
        f"{k}:{tf.get(k, '')}" for k in ["D1", "H4", "H1", "M15", "M5", "M3"]
    )
    return summary, str(setup.get("entry_zone", "")), str(setup.get("stop_loss", "")), tp_text, str(analysis.get("confidence", ""))


@app.get("/api/health")
def health():
    status = db.storage_status()
    try: scheduler = db.get_state("auto").get("status", "idle")
    except Exception: scheduler = "unavailable"
    return {"status": "ok", "provider": "twelve_data", "storage": status["backend"],
            "mongodb": (status.get("mongo") or {}).get("status", "not-configured"), "scheduler": scheduler}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if current_user(request):
        return RedirectResponse(url="/", status_code=302)
    return render(request, "login.html", {"request": request, "error": None})


@app.post("/login", response_class=HTMLResponse)
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    username = username.strip()
    if verify_user(username, password):
        request.session["user"] = username
        return RedirectResponse(url="/", status_code=302)
    return render(request, "login.html", {"request": request, "error": "Invalid username or password."}, 401)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=302)


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return render(request, "index.html", {"request": request, "user": user})


@app.get("/api/me")
def api_me(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"authenticated": False}, status_code=401)
    return {"authenticated": True, "username": user["username"]}


DEFAULT_SYMBOLS = [
    "XAUUSD", "BTCUSD", "ETHUSD", "GBPUSD", "EURUSD", "USDJPY",
    "USDCHF", "USDCAD", "AUDUSD", "NZDUSD", "USDCNH", "XAGUSD",
    "OILUSD", "NAS100", "US30", "SPX500",
]


@app.get("/api/symbols")
def api_symbols(request: Request):
    require_user(request)
    return {"symbols": DEFAULT_SYMBOLS}


@app.get("/api/analyses")
def api_analyses(request: Request, limit: int = 50, symbol: Optional[str] = None):
    require_user(request)
    rows = db.list_analyses(limit=max(1, min(limit, 500)), symbol=symbol)
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["analysis"] = json.loads(item.get("analysis_json") or "{}")
        except Exception:
            item["analysis"] = {}
        out.append(item)
    return {"items": out}


@app.get("/api/analyses/{analysis_id}")
def api_analysis_detail(analysis_id: int, request: Request):
    require_user(request)
    row = db.get_analysis(analysis_id)
    if not row:
        raise HTTPException(status_code=404, detail="Analysis not found")
    try:
        row["analysis"] = json.loads(row.get("analysis_json") or "{}")
    except Exception:
        row["analysis"] = {}
    return row


@app.post("/api/analyze")
async def api_analyze(request: Request):
    user = require_user(request)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    symbol = clean_symbol(payload.get("symbol"))
    if not symbol:
        raise HTTPException(status_code=400, detail="A valid symbol is required")

    snapshot = await fetch_twelve_data_snapshot(symbol)
    if not snapshot.get("ok") or not snapshot.get("data"):
        detail = snapshot.get("error") or "Twelve Data returned no usable candle data."
        raise HTTPException(status_code=502, detail=f"Market data unavailable: {detail}")
    try:
        analysis = await analyze_symbol(symbol, snapshot)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Analysis failed: {exc}")

    markdown = analysis_to_markdown(analysis)
    setup = analysis.get("setup") or {}
    tf_summary, entry, sl, tp_text, confidence = _parse_analysis(analysis)
    settings = db.get_settings()
    analysis_id = db.save_analysis(
        symbol=symbol,
        timeframe_summary=tf_summary,
        bias=str(analysis.get("bias", "")),
        entry=entry,
        stop_loss=sl,
        take_profit=tp_text,
        confidence=confidence,
        analysis_json=analysis,
        analysis_markdown=markdown,
        created_by=user["username"],
        source="manual",
    )

    signal_id = None
    verification = analysis.get("verification") or {}
    if str(setup.get("direction") or "No Trade").lower() not in {"no trade", "n/a", "none", ""} \
            and verification.get("status") != "REJECT":
        signal_id = db.create_signal(
            analysis_id=analysis_id, symbol=symbol,
            direction=str(setup.get("direction", "")), confidence=confidence,
            risk_reward=str(setup.get("risk_reward", "")), entry=entry,
            stop_loss=sl, take_profit=tp_text, source="manual",
        )

    notification = {"attempted": False, "ok": False, "detail": "Notifications disabled"}
    try:
        from .telegram import notify_analysis

        notification = await notify_analysis(settings, analysis, symbol, "manual", analysis_id)
        if notification.get("attempted"):
            db.log_notification(symbol, notification.get("ok", False), str(notification.get("detail", ""))[:500])
    except Exception as exc:
        notification = {"attempted": True, "ok": False, "detail": str(exc)[:300]}

    row = db.get_analysis(analysis_id)
    return {
        "ok": True,
        "id": analysis_id,
        "signal_id": signal_id,
        "analysis": analysis,
        "markdown": markdown,
        "notification": notification,
        "snapshot_meta": {
            "ok": snapshot.get("ok"),
            "provider": snapshot.get("provider"),
            "td_symbol": snapshot.get("td_symbol"),
            "data_keys": sorted((snapshot.get("data") or {}).keys()),
            "entry_timeframes": snapshot.get("entry_timeframes"),
            "note": snapshot.get("note"),
            "error": snapshot.get("error"),
        },
        "created_at": row.get("created_at") if row else None,
    }


# --- Settings, watchlist and database --------------------------------------

@app.get("/api/settings")
def api_get_settings(request: Request):
    require_user(request)
    return {"settings": public_settings(), "database": db.storage_status()}


@app.post("/api/settings")
async def api_save_settings(request: Request):
    require_user(request)
    try:
        payload = await request.json()
    except Exception:
        payload = {}

    current = db.get_settings()
    interval = payload.get("auto_interval_minutes", current.get("auto_interval_minutes"))
    try:
        interval = int(interval)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Interval must be 3 or 5")
    if interval not in {3, 5}:
        raise HTTPException(status_code=400, detail="Interval must be 3 or 5 minutes")

    notify_mode = str(payload.get("notify_mode", current.get("notify_mode")) or "signals").lower()
    if notify_mode not in {"all", "signals"}:
        raise HTTPException(status_code=400, detail="Invalid notification mode")
    min_conf = str(payload.get("notify_min_confidence", current.get("notify_min_confidence")) or "Low")
    if min_conf.title() not in {"Low", "Medium", "High"}:
        raise HTTPException(status_code=400, detail="Invalid minimum confidence")

    token = str(payload.get("telegram_bot_token", "__KEEP__") or "__KEEP__").strip()
    if token == "__KEEP__":
        token = str(current.get("telegram_bot_token") or "")
    chat = str(payload.get("telegram_chat_id", "__KEEP__") or "__KEEP__").strip()
    if chat == "__KEEP__":
        chat = str(current.get("telegram_chat_id") or "")
    if token and ":" not in token:
        raise HTTPException(status_code=400, detail="Telegram bot token looks invalid")
    if chat and not chat.lstrip("-").isdigit():
        raise HTTPException(status_code=400, detail="Telegram chat ID must be numeric")

    values = {
        "auto_run_enabled": bool(payload.get("auto_run_enabled", current.get("auto_run_enabled"))),
        "auto_interval_minutes": interval,
        "auto_symbols": _clean_symbols(payload.get("auto_symbols", current.get("auto_symbols"))),
        "notify_enabled": bool(payload.get("notify_enabled", current.get("notify_enabled"))),
        "notify_mode": notify_mode,
        "notify_min_confidence": min_conf.title(),
        "telegram_bot_token": token,
        "telegram_chat_id": chat,
        "auto_owner": current.get("auto_owner") or "scheduler",
    }
    db.save_settings(values)
    return {"ok": True, "settings": public_settings()}


@app.get("/api/watchlist")
def api_watchlist(request: Request):
    require_user(request)
    return {"symbols": db.get_settings().get("auto_symbols", [])}


@app.post("/api/watchlist")
async def api_watchlist_add(request: Request):
    require_user(request)
    payload = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    symbol = clean_symbol(payload.get("symbol"))
    if not symbol:
        raise HTTPException(status_code=400, detail="Invalid symbol")
    current = list(db.get_settings().get("auto_symbols") or [])
    if symbol not in current:
        if len(current) >= MAX_AUTO_SYMBOLS:
            raise HTTPException(status_code=400, detail=f"Watchlist limit is {MAX_AUTO_SYMBOLS} symbols")
        current.append(symbol)
        db.save_settings({"auto_symbols": current})
    return {"ok": True, "symbols": current}


@app.delete("/api/watchlist")
async def api_watchlist_remove(request: Request):
    require_user(request)
    payload = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    symbol = clean_symbol(payload.get("symbol"))
    current = [s for s in (db.get_settings().get("auto_symbols") or []) if clean_symbol(s) != symbol]
    db.save_settings({"auto_symbols": current})
    return {"ok": True, "symbols": current}


@app.get("/api/settings/database")
def api_database_status(request: Request):
    require_user(request)
    return db.storage_status()


@app.post("/api/settings/database")
async def api_database_connect(request: Request):
    require_user(request)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    try:
        status = db.set_mongodb_uri(str(payload.get("uri") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    mongo = status.get("mongo") or {}
    if not mongo.get("ok"):
        raise HTTPException(status_code=502, detail=f"MongoDB connection failed: {mongo.get('error', 'unknown')}")
    return {"ok": True, "database": status}


@app.post("/api/settings/test-telegram")
async def api_test_telegram(request: Request):
    require_user(request)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    settings = db.get_settings()
    token = str(payload.get("bot_token") or "__KEEP__").strip()
    chat = str(payload.get("chat_id") or "__KEEP__").strip()
    if token == "__KEEP__":
        token = str(settings.get("telegram_bot_token") or "")
    if chat == "__KEEP__":
        chat = str(settings.get("telegram_chat_id") or "")
    result = await send_message(token, chat, "✅ SMC/ICT Agent test message. Telegram notifications are connected.")
    db.log_notification("TEST", bool(result.get("ok")), str(result.get("error", "Test message sent"))[:500])
    return {"ok": bool(result.get("ok")), "detail": result.get("error", "Test message sent successfully")}


# --- Automation -------------------------------------------------------------

@app.get("/api/scheduler/status")
def api_scheduler_status(request: Request):
    require_user(request)
    settings = db.get_settings()
    return {
        "enabled": bool(settings.get("auto_run_enabled")),
        "interval_minutes": settings.get("auto_interval_minutes", 3),
        "symbols": settings.get("auto_symbols", []),
        "state": db.get_state("auto"),
        "database": db.storage_status()["backend"],
    }


@app.post("/api/scheduler/run-now")
async def api_scheduler_run_now(request: Request):
    require_user(request)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    symbols = _clean_symbols(payload.get("symbols")) if payload.get("symbols") else None
    return await run_auto_cycle(force=True, symbols=symbols)


@app.post("/api/scheduler/poll")
async def api_scheduler_poll(request: Request):
    require_user(request)
    return await run_auto_cycle()


def _cron_authorized(request: Request) -> bool:
    if not CRON_SECRET:
        return False
    header = request.headers.get("authorization", "")
    supplied = header[7:].strip() if header.lower().startswith("bearer ") else request.headers.get("x-cron-secret", "")
    return bool(supplied) and secrets.compare_digest(supplied, CRON_SECRET)


@app.api_route("/api/cron/tick", methods=["GET", "POST"])
async def api_cron_tick(request: Request):
    if not _cron_authorized(request):
        raise HTTPException(status_code=401, detail="Invalid cron secret")
    return await run_auto_cycle()


# --- Signals, performance and notification log ------------------------------

@app.get("/api/signals")
def api_signals(request: Request, limit: int = 100, symbol: Optional[str] = None, status: Optional[str] = None):
    require_user(request)
    return {"items": db.list_signals(limit=max(1, min(limit, 500)), symbol=symbol, status=status)}


@app.post("/api/signals/{signal_id}/outcome")
async def api_signal_outcome(signal_id: int, request: Request):
    require_user(request)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    status = str(payload.get("status") or "").lower()
    if status not in {"win", "loss", "breakeven", "pending"}:
        raise HTTPException(status_code=400, detail="Status must be win, loss, breakeven or pending")
    try:
        realized_r = float(payload.get("realized_r") or 0)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="realized_r must be a number")
    row = db.update_signal(signal_id, {
        "status": status,
        "realized_r": realized_r,
        "outcome_notes": str(payload.get("notes") or "")[:500],
    })
    if not row:
        raise HTTPException(status_code=404, detail="Signal not found")
    return {"ok": True, "signal": row, "stats": db.signal_stats()}


@app.get("/api/stats")
def api_stats(request: Request):
    require_user(request)
    stats = db.signal_stats()
    stats["recent_analyses"] = len(db.list_analyses(limit=500))
    stats["storage"] = db.storage_status()["backend"]
    return stats


@app.get("/api/notifications")
def api_notifications(request: Request, limit: int = 50):
    require_user(request)
    return {"items": db.list_notifications(limit=max(1, min(limit, 200)))}
