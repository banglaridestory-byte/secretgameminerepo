import json
import re
from typing import Any
import httpx
from .config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL

SYSTEM_PROMPT = """You are an elite institutional trading analyst specializing in Smart Money Concepts (SMC) and ICT (Inner Circle Trader) methodology.
You analyze markets with precision and discipline. You do NOT give financial advice disclaimers in the body; you produce a clear technical plan.

Core expertise:
- Market structure: BOS (Break of Structure), CHoCH (Change of Character), trend/range identification
- Liquidity: buy-side/sell-side liquidity, equal highs/lows, liquidity sweeps, stop hunts
- PD Arrays: Order Blocks (OB), Breaker Blocks, Mitigation Blocks, Fair Value Gaps (FVG/imbalance), Inversion FVG, Balanced Price Range (BPR)
- Premium/Discount (OTE / Fibonacci 0.62-0.79 retracement zone)
- Timeframe alignment: HTF bias (D1/H4) -> MTF confirmation (H1/M15) -> LTF entry (M5/M3)
- Session context (London/NY/Asia) and relative equal highs/lows
- Risk management: clear invalidation, R:R, position sizing note (general)

Rules:
- Use the provided market snapshot data when available. If data is missing, be explicit about assumptions and base the plan on the most plausible structure; lower confidence accordingly.
- Always produce a concrete plan with entry, SL, TP(s), and invalidation.
- Prefer asymmetric setups (R:R >= 2). If no clean setup exists, say "NO TRADE" and explain what to wait for.
- Be decisive but honest about uncertainty.

OUTPUT FORMAT:
Return ONLY a valid JSON object (no markdown fences, no extra text) with this exact schema:
{
  "symbol": "string",
  "bias": "Bullish|Bearish|Neutral",
  "confidence": "High|Medium|Low",
  "timeframe_summary": {
    "D1": "short bias/structure note",
    "H4": "short bias/structure note",
    "H1": "short bias/structure note",
    "M15": "short bias/structure note",
    "M5": "short entry-timeframe note (5min candles)",
    "M3": "short trigger-timeframe note (3min candles)"
  },
  "market_structure": "concise structure summary",
  "key_levels": [
    {"type": "OB|FVG|Liquidity|BPR|Breaker|Swing|Other", "timeframe": "D1|H4|H1|M15|M5|M3", "price": "level or range", "note": "why it matters"}
  ],
  "setup": {
    "name": "setup name (e.g. OTE + OB + FVG)",
    "direction": "Long|Short|No Trade",
    "entry_zone": "price or range",
    "entry_trigger": "what confirms entry",
    "stop_loss": "price",
    "take_profit": ["tp1", "tp2", "tp3"],
    "risk_reward": "e.g. 1:3.2",
    "invalidation": "what invalidates the idea"
  },
  "execution_notes": ["bullet point notes"],
  "risks": ["key risks / what could go wrong"],
  "summary": "2-4 sentence executive summary"
}
"""


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _json_loads(text: str) -> dict[str, Any] | None:
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _balanced_json_candidate(text: str) -> str | None:
    """Find the first balanced {...} block, even when extra prose surrounds it."""
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    # truncated JSON: return from first brace to end so we can try closing it
    return text[start:]


def _repair_json(text: str) -> dict[str, Any] | None:
    """Best-effort repair for truncated JSON / trailing commas from an LLM response."""
    cleaned = re.sub(r",\s*([}\]])", r"\1", text)
    obj = _json_loads(cleaned)
    if obj is not None:
        return obj

    start = cleaned.find("{")
    if start < 0:
        return None
    # scan and close any unclosed string/array/object
    stack: list[str] = []
    in_str = False
    escaped = False
    for ch in cleaned[start:]:
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if stack:
                stack.pop()
    candidate = cleaned[start:]
    if in_str:
        candidate += '"'
    candidate += "".join("}" if c == "{" else "]" for c in reversed(stack))
    candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
    return _json_loads(candidate)


def _extract_json(text: str) -> dict[str, Any]:
    text = _strip_fences(text)
    obj = _json_loads(text)
    if obj is not None:
        return obj

    candidate = _balanced_json_candidate(text)
    if candidate:
        obj = _json_loads(candidate)
        if obj is not None:
            return obj
        obj = _repair_json(candidate)
        if obj is not None:
            return obj

    obj = _repair_json(text)
    if obj is not None:
        return obj
    raise ValueError("Model response could not be parsed as JSON")


def _normalize_result(data: dict[str, Any], symbol: str) -> dict[str, Any]:
    # Ensure required keys exist with sane defaults
    data.setdefault("symbol", symbol.upper())
    data.setdefault("bias", "Neutral")
    data.setdefault("confidence", "Low")
    tf = data.setdefault("timeframe_summary", {})
    for k in ["D1", "H4", "H1", "M15", "M5", "M3"]:
        tf.setdefault(k, "N/A")
    data.setdefault("market_structure", "N/A")
    data.setdefault("key_levels", [])
    setup = data.setdefault("setup", {})
    setup.setdefault("name", "N/A")
    setup.setdefault("direction", "No Trade")
    setup.setdefault("entry_zone", "N/A")
    setup.setdefault("entry_trigger", "N/A")
    setup.setdefault("stop_loss", "N/A")
    tps = setup.setdefault("take_profit", [])
    if isinstance(tps, str):
        setup["take_profit"] = [tps]
    setup.setdefault("risk_reward", "N/A")
    setup.setdefault("invalidation", "N/A")
    data.setdefault("execution_notes", [])
    data.setdefault("risks", [])
    data.setdefault("summary", "")
    return data


async def _chat_completion(messages: list[dict[str, str]], max_tokens: int = 4000, json_mode: bool = True) -> str:
    url = f"{DEEPSEEK_BASE_URL}/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {
        "model": DEEPSEEK_MODEL,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    async with httpx.AsyncClient(timeout=22) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code >= 400 and json_mode:
            # Some accounts/models do not support JSON mode; retry without it.
            payload.pop("response_format", None)
            resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"DeepSeek API error {resp.status_code}: {resp.text[:500]}")
        body = resp.json()

    content = (
        body.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
    )
    if not content:
        raise RuntimeError("DeepSeek returned empty content")
    return content


async def analyze_symbol(symbol: str, snapshot: dict[str, Any]) -> dict[str, Any]:
    if not DEEPSEEK_API_KEY:
        raise RuntimeError("DEEPSEEK_API_KEY is not configured")

    user_prompt = f"""Analyze this trading symbol using SMC/ICT methodology.

SYMBOL: {symbol.upper()}

LIVE MARKET SNAPSHOT (from MCP tools; may be partial):
{json.dumps(snapshot, ensure_ascii=False, indent=2)[:40000]}

Task:
- Determine HTF (D1/H4) bias and draw on liquidity/structure.
- Align H1/M15 confirmation with M5 entry and M3 trigger (M3 candles are aggregated from 1min data).
- Identify key PD arrays (OB/FVG/liquidity) on the entry timeframes and give concrete entry, SL, TP levels.
- If the data is insufficient for exact prices, state assumptions clearly. If no trade, be explicit.
- Return ONLY the JSON object as specified. Keep the JSON compact but complete so it is never truncated."""

    content = await _chat_completion(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=4000,
        json_mode=True,
    )

    try:
        data = _extract_json(content)
    except Exception:
        # Ask the model to repair its own output instead of failing the request.
        fixer_prompt = (
            "Fix the following text so it is strictly valid JSON. Keep all analysis content. "
            "Return only the corrected JSON object, no markdown fences, no commentary.\n\n"
            + content[:16000]
        )
        fixed = await _chat_completion(
            [
                {"role": "system", "content": "You are a strict JSON repairer. Output only valid JSON."},
                {"role": "user", "content": fixer_prompt},
            ],
            max_tokens=4000,
            json_mode=False,
        )
        try:
            data = _extract_json(fixed)
        except Exception:
            # Final graceful fallback: never surface a raw 502 for a parsing issue.
            data = {
                "symbol": symbol.upper(),
                "bias": "Neutral",
                "confidence": "Low",
                "summary": content[:1500],
                "execution_notes": [
                    "Agent output could not be parsed into structured JSON; raw model text is preserved in the summary."
                ],
                "parse_warning": True,
            }

    data = _normalize_result(data, symbol)

    # Independent second-pass verification by DeepSeek. This is a review pass,
    # not a guarantee that a trade is valid or profitable.
    verify_prompt = f"""Independently audit the proposed SMC/ICT analysis against the supplied OHLCV snapshot.
Do not invent prices or claim a candle/structure event that is not supported by the data.
Check: (1) directional consistency, (2) entry/SL/TP ordering for Long or Short,
(3) whether the stated R:R is plausible, (4) timeframe alignment, and
(5) whether the snapshot is sufficient. If uncertain, mark CAUTION. If materially
contradictory or unsafe/incoherent, mark REJECT and recommend NO TRADE.
Return only JSON: {{"status":"PASS|CAUTION|REJECT","confidence_pct":0,"issues":["..."],"summary":"..."}}

MARKET DATA:
{json.dumps(snapshot, ensure_ascii=False)[:30000]}

PROPOSED ANALYSIS:
{json.dumps(data, ensure_ascii=False)[:12000]}
"""
    try:
        verified_text = await _chat_completion(
            [
                {"role": "system", "content": "You are a skeptical independent trading risk reviewer. Return only valid JSON."},
                {"role": "user", "content": verify_prompt},
            ],
            max_tokens=1000,
            json_mode=True,
        )
        verification = _extract_json(verified_text)
        status = str(verification.get("status", "CAUTION")).upper()
        if status not in {"PASS", "CAUTION", "REJECT"}:
            status = "CAUTION"
        try:
            pct = max(0, min(100, int(verification.get("confidence_pct", 0))))
        except (TypeError, ValueError):
            pct = 0
        data["verification"] = {
            "status": status,
            "confidence_pct": pct,
            "issues": verification.get("issues", []) if isinstance(verification.get("issues", []), list) else [],
            "summary": str(verification.get("summary", "")),
        }
        if status == "REJECT":
            data["setup"]["direction"] = "No Trade"
            data["setup"]["entry_zone"] = "N/A - rejected by verification"
            data["execution_notes"].append("Verification rejected the proposed setup; do not treat it as an entry signal.")
        elif status == "CAUTION":
            data["execution_notes"].append("Verification flagged uncertainty; wait for additional confirmation.")
    except Exception as exc:
        data["verification"] = {
            "status": "UNAVAILABLE",
            "confidence_pct": 0,
            "issues": ["Second-pass verification failed."],
            "summary": str(exc)[:300],
        }
        data["setup"]["direction"] = "No Trade"
        data["execution_notes"].append("Verification unavailable; no trade signal is issued.")

    return data


def analysis_to_markdown(data: dict[str, Any]) -> str:
    tf = data.get("timeframe_summary", {})
    setup = data.get("setup", {})
    lines = []
    lines.append(f"# {data.get('symbol','')} Analysis (SMC/ICT)")
    lines.append("")
    lines.append(f"**Bias:** {data.get('bias','N/A')}  |  **Confidence:** {data.get('confidence','N/A')}")
    lines.append("")
    lines.append("## Timeframe Summary")
    for k in ["D1", "H4", "H1", "M15", "M5", "M3"]:
        lines.append(f"- **{k}:** {tf.get(k,'N/A')}")
    lines.append("")
    lines.append("## Setup")
    lines.append(f"- **Name:** {setup.get('name','N/A')}")
    lines.append(f"- **Direction:** {setup.get('direction','N/A')}")
    lines.append(f"- **Entry Zone:** {setup.get('entry_zone','N/A')}")
    lines.append(f"- **Trigger:** {setup.get('entry_trigger','N/A')}")
    lines.append(f"- **Stop Loss:** {setup.get('stop_loss','N/A')}")
    tps = setup.get('take_profit', [])
    if isinstance(tps, list):
        for i, tp in enumerate(tps, 1):
            lines.append(f"- **TP{i}:** {tp}")
    else:
        lines.append(f"- **TP:** {tps}")
    lines.append(f"- **R:R:** {setup.get('risk_reward','N/A')}")
    lines.append(f"- **Invalidation:** {setup.get('invalidation','N/A')}")
    lines.append("")
    lines.append("## Market Structure")
    lines.append(str(data.get("market_structure", "N/A")))
    lines.append("")
    lines.append("## Key Levels")
    levels = data.get("key_levels", []) or []
    if levels:
        for lvl in levels:
            lines.append(f"- [{lvl.get('timeframe','')}] {lvl.get('type','')}: {lvl.get('price','')} - {lvl.get('note','')}")
    else:
        lines.append("- N/A")
    lines.append("")
    lines.append("## Execution Notes")
    for n in data.get("execution_notes", []) or []:
        lines.append(f"- {n}")
    if not data.get("execution_notes"):
        lines.append("- N/A")
    lines.append("")
    lines.append("## Risks")
    for r in data.get("risks", []) or []:
        lines.append(f"- {r}")
    if not data.get("risks"):
        lines.append("- N/A")
    lines.append("")
    lines.append("## DeepSeek Verification")
    verification = data.get("verification", {}) or {}
    lines.append(f"- **Status:** {verification.get('status', 'UNAVAILABLE')} ({verification.get('confidence_pct', 0)}%)")
    lines.append(str(verification.get("summary", "")))
    for issue in verification.get("issues", []) or []:
        lines.append(f"- {issue}")
    lines.append("")
    lines.append("## Summary")
    lines.append(str(data.get("summary", "")))
    return "\n".join(lines)
