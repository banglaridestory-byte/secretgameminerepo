import json
from datetime import datetime
from typing import Optional

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .agent import analyze_symbol, analysis_to_markdown
from .auth import get_user, verify_user
from .config import APP_SECRET, BASE_DIR
from .db import get_analysis, init_db, list_analyses, save_analysis
from .twelve_data import fetch_twelve_data_snapshot

app = FastAPI(title="SMC/ICT Trading Agent", docs_url=None, redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=APP_SECRET, same_site="lax", https_only=bool(__import__("os").getenv("VERCEL")), max_age=60 * 60 * 12)

templates = Jinja2Templates(directory=str(BASE_DIR / "src" / "templates"))
static_dir = BASE_DIR / "src" / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.on_event("startup")
def on_startup():
    init_db()


def current_user(request: Request) -> Optional[dict]:
    username = request.session.get("user")
    if not username:
        return None
    return get_user(username)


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


@app.get("/api/health")
def health():
    return {"status": "ok", "provider": "twelve_data"}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if current_user(request):
        return RedirectResponse(url="/", status_code=302)
    return templates.TemplateResponse("login.html", {"request": request, "error": None})


@app.post("/login", response_class=HTMLResponse)
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    username = username.strip()
    if verify_user(username, password):
        request.session["user"] = username
        return RedirectResponse(url="/", status_code=302)
    return templates.TemplateResponse(
        "login.html",
        {"request": request, "error": "Invalid username or password."},
        status_code=401,
    )


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=302)


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse("index.html", {"request": request, "user": user})


@app.get("/api/me")
def api_me(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"authenticated": False}, status_code=401)
    return {"authenticated": True, "username": user["username"]}


DEFAULT_SYMBOLS = [
    "XAUUSD", "BTCUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD",
    "AUDUSD", "NZDUSD", "USDCNH", "USDSEK", "EURUSD",
]


@app.get("/api/symbols")
def api_symbols(request: Request):
    require_user(request)
    return {"symbols": DEFAULT_SYMBOLS}


@app.get("/api/analyses")
def api_analyses(request: Request, limit: int = 50, symbol: Optional[str] = None):
    require_user(request)
    limit = max(1, min(limit, 200))
    rows = list_analyses(limit=limit, symbol=symbol)
    out = []
    for r in rows:
        item = {k: v for k, v in r.items() if k != "analysis_json"}
        try:
            item["analysis"] = json.loads(r.get("analysis_json") or "{}")
        except Exception:
            item["analysis"] = {}
        out.append(item)
    return {"items": out}


@app.get("/api/analyses/{analysis_id}")
def api_analysis_detail(analysis_id: int, request: Request):
    require_user(request)
    row = get_analysis(analysis_id)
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
    symbol = (payload.get("symbol") or "").strip().upper()
    if not symbol:
        raise HTTPException(status_code=400, detail="Symbol is required")
    if len(symbol) > 20 or any(c for c in symbol if not (c.isalnum() or c in ".:_-/")):
        raise HTTPException(status_code=400, detail="Invalid symbol")

    snapshot = await fetch_twelve_data_snapshot(symbol)
    if not snapshot.get("ok") or not snapshot.get("data"):
        detail = snapshot.get("error") or "Twelve Data returned no usable candle data."
        raise HTTPException(status_code=502, detail=f"Market data unavailable: {detail}")
    try:
        analysis = await analyze_symbol(symbol, snapshot)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Analysis failed: {e}")

    markdown = analysis_to_markdown(analysis)
    setup = analysis.get("setup", {}) or {}
    tps = setup.get("take_profit", [])
    tp_str = " | ".join([str(x) for x in tps if x]) if isinstance(tps, list) else str(tps)
    tf_sum = analysis.get("timeframe_summary", {}) or {}

    analysis_id = save_analysis(
        symbol=symbol,
        timeframe_summary=f"D1:{tf_sum.get('D1','')} | H4:{tf_sum.get('H4','')} | H1:{tf_sum.get('H1','')} | M15:{tf_sum.get('M15','')}",
        bias=str(analysis.get("bias", "")),
        entry=str(setup.get("entry_zone", "")),
        stop_loss=str(setup.get("stop_loss", "")),
        take_profit=tp_str,
        confidence=str(analysis.get("confidence", "")),
        analysis_json=analysis,
        analysis_markdown=markdown,
        created_by=user["username"],
    )

    row = get_analysis(analysis_id)
    return {
        "ok": True,
        "id": analysis_id,
        "analysis": analysis,
        "markdown": markdown,
        "snapshot_meta": {
            "ok": snapshot.get("ok"),
            "provider": snapshot.get("provider"),
            "td_symbol": snapshot.get("td_symbol"),
            "tools_count": len(snapshot.get("tools", []) or []),
            "data_keys": list((snapshot.get("data") or {}).keys())[:20],
            "note": snapshot.get("note"),
            "error": snapshot.get("error"),
        },
        "created_at": row.get("created_at") if row else None,
    }
