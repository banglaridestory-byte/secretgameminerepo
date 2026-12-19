from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from src.db import list_analyses, save_analysis
from src.twelve_data import fetch_price, fetch_time_series

app = FastAPI(title="TraderAgent Twelve Data")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def home():
    index_file = TEMPLATES_DIR / "index.html"
    if index_file.exists():
        return index_file.read_text(encoding="utf-8")
    return "<h1>TraderAgent Running</h1>"


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/market/{symbol:path}")
async def market_data(
    symbol: str,
    interval: str = Query(default="1h"),
    outputsize: int = Query(default=50, ge=5, le=500),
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
async def price_data(symbol: str):
    try:
        return await fetch_price(symbol=symbol)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/api/history")
def history(limit: int = Query(default=20, ge=1, le=100)):
    return {"items": list_analyses(limit=limit)}
