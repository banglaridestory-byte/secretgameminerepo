"""Telegram Bot notification channel for analysis signals."""

import html
from typing import Any

import httpx

from .config import TELEGRAM_BOT_TOKEN_ENV, TELEGRAM_CHAT_ID_ENV

TELEGRAM_API = "https://api.telegram.org"


def escape(value: Any) -> str:
    return html.escape(str(value if value is not None else "-"), quote=False)


def resolve_credentials(settings: dict[str, Any]) -> tuple[str, str]:
    token = str(settings.get("telegram_bot_token") or "").strip() or TELEGRAM_BOT_TOKEN_ENV
    chat = str(settings.get("telegram_chat_id") or "").strip() or TELEGRAM_CHAT_ID_ENV
    return token, chat


def configured(settings: dict[str, Any]) -> bool:
    token, chat = resolve_credentials(settings)
    return bool(token and chat)


async def send_message(token: str, chat_id: str, text: str) -> dict[str, Any]:
    if not token or not chat_id:
        return {"ok": False, "error": "Telegram bot token and chat ID are required"}
    url = f"{TELEGRAM_API}/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text[:3900],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(url, json=payload)
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code >= 400 or not body.get("ok"):
            desc = (body.get("description") or resp.text[:200] or f"HTTP {resp.status_code}")
            return {"ok": False, "error": str(desc)[:300]}
        return {"ok": True, "message_id": (body.get("result") or {}).get("message_id")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def confidence_rank(value: Any) -> int:
    return {"low": 1, "medium": 2, "high": 3}.get(str(value or "").strip().lower(), 0)


def should_notify(settings: dict[str, Any], analysis: dict[str, Any]) -> bool:
    setup = analysis.get("setup") or {}
    direction = str(setup.get("direction") or "No Trade")
    verification = analysis.get("verification") or {}
    actionable = direction.lower() not in {"no trade", "n/a", "none", ""}
    if verification.get("status") == "REJECT" or direction.lower() == "no trade":
        return False
    if settings.get("notify_mode") == "all":
        return True
    if not actionable:
        return False
    minimum = confidence_rank(settings.get("notify_min_confidence"))
    return confidence_rank(analysis.get("confidence")) >= minimum


def format_signal(analysis: dict[str, Any], symbol: str, source: str, analysis_id: int) -> str:
    setup = analysis.get("setup") or {}
    verification = analysis.get("verification") or {}
    tf = analysis.get("timeframe_summary") or {}
    tps = setup.get("take_profit") or []
    if isinstance(tps, str):
        tps = [tps]
    tp_text = " / ".join(str(t) for t in tps) if tps else "-"
    source_label = "AUTO" if source == "auto" else "MANUAL"

    lines = [
        f"📊 <b>SMC/ICT SIGNAL · {escape(symbol)}</b>",
        f"Mode: {source_label} · Report #{analysis_id}",
        f"Bias: <b>{escape(analysis.get('bias'))}</b> · Confidence: {escape(analysis.get('confidence'))}",
        f"Setup: {escape(setup.get('name'))} · Direction: <b>{escape(setup.get('direction'))}</b>",
        "",
        f"Entry: {escape(setup.get('entry_zone'))}",
        f"SL: {escape(setup.get('stop_loss'))}",
        f"TP: {escape(tp_text)}",
        f"R:R: {escape(setup.get('risk_reward'))}",
        "",
        f"Trigger: {escape(setup.get('entry_trigger'))}",
        f"HTF: {escape(tf.get('H4') or tf.get('D1'))}",
        f"Entry TF: {escape(tf.get('M5'))} · Trigger TF: {escape(tf.get('M3'))}",
        f"Verify: {escape(verification.get('status'))} ({verification.get('confidence_pct', 0)}%)",
        "",
        f"{escape(analysis.get('summary'))}",
        "",
        "<i>Educational analysis only. Not financial advice.</i>",
    ]
    return "\n".join(lines)


async def notify_analysis(
    settings: dict[str, Any],
    analysis: dict[str, Any],
    symbol: str,
    source: str,
    analysis_id: int,
) -> dict[str, Any]:
    """Send a notification when the settings allow it. Never raises."""
    token, chat = resolve_credentials(settings)
    if not settings.get("notify_enabled"):
        return {"attempted": False, "ok": False, "detail": "Notifications disabled"}
    if not token or not chat:
        return {"attempted": False, "ok": False, "detail": "Telegram bot token or chat ID missing"}
    if not should_notify(settings, analysis):
        return {"attempted": False, "ok": False, "detail": "Filtered by notify mode / confidence / direction"}

    message = format_signal(analysis, symbol, source, analysis_id)
    result = await send_message(token, chat, message)
    return {
        "attempted": True,
        "ok": bool(result.get("ok")),
        "detail": result.get("error", "Sent to Telegram"),
        "message": message,
    }
