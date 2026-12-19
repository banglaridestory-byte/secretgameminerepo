from pathlib import Path
from typing import Optional
from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from src.auth import get_user, verify_user
from src.config import settings
from src.db import list_analyses, save_analysis
from src.twelve_data import fetch_price, fetch_time_series

app = FastAPI(title="TraderAgent Twelve Data")
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.APP_SECRET,
    same_site="lax",
    https_only=True,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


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


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse("index.html", {"request": request, "user": user})


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if current_user(request):
        return RedirectResponse(url="/", status_code=302)
    return templates.TemplateResponse("login.html", {"request": request, "error": None})


@app.post("/login", response_class=HTMLResponse)
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    if verify_user(username.strip(), password):
        request.session["user"] = username.strip()
        return RedirectResponse(url="/", status_code=302)
    return templates.TemplateResponse(
        "login.html",
        {"request": request, "error": "Invalid username or password."},
        status_code=401,
    )


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=302)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/market/{symbol:path}")
async def market_data(
    symbol: str,
    interval: str = Query(default="1h"),
    outputsize: int = Query(default=50, ge=5, le=500),
    _user: dict = Depends(require_user),
):
    try:
        series = await fetch_time_series(symbol=symbol, interval=interval, outputsize=outputsize)
        values = series.get("values", [])
        latest = values[0] if values else None
        summary = {"latest": latest, "count": len(values)}
        analysis_id = save_analysis(symbol, interval, summary)
        return {"id": analysis_id, "data": series}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/api/price/{symbol:path}")
async def price_data(symbol: str, _user: dict = Depends(require_user)):
    try:
        return await fetch_price(symbol=symbol)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/api/history")
def history(limit: int = Query(default=20, ge=1, le=100), _user: dict = Depends(require_user)):
    return {"items": list_analyses(limit=limit)}
