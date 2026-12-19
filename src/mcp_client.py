import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from .config import MCP_URL, MCP_KEY

def re_find_json_objects(text: str):
    # very small helper to salvage JSON objects from SSE blobs
    objs = []
    for m in re.finditer(r"\{.*?\}", text, re.DOTALL):
        s = m.group(0)
        try:
            objs.append(json.loads(s))
        except Exception:
            continue
    return objs

# Lazy MCP SDK imports so the web app can still boot if MCP/pydantic deps mismatch.
# (Fixes: ImportError from pydantic internals when mcp package version is incompatible.)
try:
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    _MCP_IMPORT_ERROR = None
except Exception as _e:  # pragma: no cover
    ClientSession = None  # type: ignore
    streamablehttp_client = None  # type: ignore
    _MCP_IMPORT_ERROR = _e


class MCPMarketDataClient:
    def __init__(self, url: str = MCP_URL, key: str = MCP_KEY):
        self.url = url
        self.key = key
        self._rpc_id = 0
        self._session_id: str | None = None

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _next_id(self) -> int:
        self._rpc_id += 1
        return self._rpc_id

    async def _rpc(self, method: str, params: dict[str, Any] | None = None, request_id: int | None = None) -> dict[str, Any]:
        """Minimal MCP Streamable HTTP JSON-RPC client (fallback when mcp SDK is unavailable/broken)."""
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if request_id is not None:
            payload["id"] = request_id
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(self.url, headers=self._headers(), json=payload)
            # capture session id if provided
            sid = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
            if sid:
                self._session_id = sid
            if resp.status_code >= 400:
                raise RuntimeError(f"MCP HTTP {resp.status_code}: {resp.text[:300]}")
            ctype = (resp.headers.get("content-type") or "").lower()
            body_text = resp.text
            if "text/event-stream" in ctype:
                # Parse SSE: take last JSON-RPC message with matching id or result
                data_lines = []
                last_obj = None
                for line in body_text.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    if line.startswith("data:"):
                        data_lines.append(line[5:].strip())
                        blob = "\n".join(data_lines).strip()
                        if blob:
                            try:
                                obj = json.loads(blob)
                                last_obj = obj
                            except Exception:
                                pass
                        data_lines = []
                if last_obj is None:
                    # try to parse any json object in stream
                    for m in re_find_json_objects(body_text):
                        last_obj = m
                if last_obj is None:
                    raise RuntimeError("MCP SSE response did not contain JSON-RPC payload")
                return last_obj
            # JSON response
            try:
                return resp.json()
            except Exception:
                # Some servers return JSON lines
                for line in body_text.splitlines():
                    line = line.strip()
                    if line.startswith("{") and line.endswith("}"):
                        try:
                            return json.loads(line)
                        except Exception:
                            continue
                raise RuntimeError(f"MCP returned non-JSON response: {body_text[:300]}")

    async def _ensure_initialized(self) -> None:
        if self._session_id:
            return
        # initialize
        init_payload = {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "trader-agent", "version": "1.0.0"},
        }
        _ = await self._rpc("initialize", init_payload, request_id=self._next_id())
        # send initialized notification (best-effort)
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                await client.post(self.url, headers=self._headers(), json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        except Exception:
            pass

    async def _call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        # Prefer official SDK if available
        if streamablehttp_client is not None and ClientSession is not None:
            headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
            async with streamablehttp_client(self.url, headers=headers, timeout=30) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(name, arguments=arguments)
                    if getattr(result, "structuredContent", None):
                        return result.structuredContent
                    texts = []
                    for item in getattr(result, "content", []) or []:
                        text = getattr(item, "text", None)
                        if text:
                            texts.append(text)
                    if texts:
                        joined = "\n".join(texts)
                        try:
                            return json.loads(joined)
                        except Exception:
                            return joined
                    return None

        # Fallback: raw JSON-RPC
        await self._ensure_initialized()
        resp = await self._rpc("tools/call", {"name": name, "arguments": arguments}, request_id=self._next_id())
        if "error" in resp:
            raise RuntimeError(resp["error"])
        result = resp.get("result", {})
        if isinstance(result, dict):
            if "structuredContent" in result:
                return result["structuredContent"]
            content = result.get("content")
            if isinstance(content, list):
                texts = [c.get("text") for c in content if isinstance(c, dict) and c.get("type") == "text" and c.get("text")]
                if texts:
                    joined = "\n".join(texts)
                    try:
                        return json.loads(joined)
                    except Exception:
                        return joined
            return result
        return result

    async def list_tools(self) -> list[dict[str, Any]]:
        if streamablehttp_client is not None and ClientSession is not None:
            headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
            async with streamablehttp_client(self.url, headers=headers, timeout=30) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    out = []
                    for t in tools.tools:
                        out.append({
                            "name": t.name,
                            "description": getattr(t, "description", None),
                            "inputSchema": getattr(t, "inputSchema", None),
                        })
                    return out

        # Fallback: raw JSON-RPC
        await self._ensure_initialized()
        resp = await self._rpc("tools/list", {}, request_id=self._next_id())
        if "error" in resp:
            raise RuntimeError(resp["error"])
        tools = (resp.get("result") or {}).get("tools") or []
        out = []
        for t in tools:
            if isinstance(t, dict):
                out.append({
                    "name": t.get("name"),
                    "description": t.get("description"),
                    "inputSchema": t.get("inputSchema"),
                })
        return [t for t in out if t.get("name")]

    async def fetch_symbol_snapshot(self, symbol: str) -> dict[str, Any]:
        """Fetch a compact live market snapshot for SMC/ICT analysis from the MCP server."""
        symbol = symbol.upper().strip()
        try:
            tools = await self.list_tools()
        except Exception as e:
            return {"ok": False, "error": f"Failed to list MCP tools: {e}", "symbol": symbol, "tools": [], "data": {}}

        tool_names = {t["name"] for t in tools}
        snapshot: dict[str, Any] = {
            "ok": True,
            "symbol": symbol,
            "tools": [t["name"] for t in tools],
            "data": {},
        }

        def iso(dt: datetime) -> str:
            return dt.replace(tzinfo=None).isoformat(timespec="seconds")

        now = datetime.now(timezone.utc)

        # 1) Current market info (bid/ask, session highs/lows, point/digits)
        if "get_marketwatch_symbols" in tool_names:
            try:
                info = await self._call_tool("get_marketwatch_symbols", {"symbol": symbol})
                rows = info.get("symbols", []) if isinstance(info, dict) else []
                match = None
                for row in rows:
                    if isinstance(row, dict) and str(row.get("symbol", "")).upper() == symbol:
                        match = row
                        break
                if match:
                    snapshot["data"]["market_info"] = {
                        k: match.get(k) for k in [
                            "symbol", "digits", "point", "bid", "ask", "price_open", "price_close",
                            "bid_high", "bid_low", "ask_high", "ask_low", "update_time", "description",
                        ]
                    }
                else:
                    snapshot["data"]["market_info"] = {"error": "Symbol not found in Market Watch", "available": [r.get("symbol") for r in rows if isinstance(r, dict)][:40]}
            except Exception as e:
                snapshot["data"]["market_info"] = {"error": str(e)}

        # 2) OHLC history across SMC/ICT timeframes
        if "get_chart_history" in tool_names:
            tf_specs = [
                ("D1", 200, timedelta(days=400)),
                ("H4", 200, timedelta(days=90)),
                ("H1", 200, timedelta(days=30)),
                ("M15", 200, timedelta(days=10)),
            ]
            for period, limit, lookback in tf_specs:
                try:
                    data = await self._call_tool(
                        "get_chart_history",
                        {
                            "symbol": symbol,
                            "period": period,
                            "datetime_from": iso(now - lookback),
                            "datetime_to": iso(now + timedelta(minutes=1)),
                            "limit": limit,
                        },
                    )
                    history = data.get("history", []) if isinstance(data, dict) else []
                    compact = []
                    for bar in history[-80:]:
                        if isinstance(bar, dict):
                            compact.append({
                                "time": bar.get("time"),
                                "o": bar.get("open"),
                                "h": bar.get("high"),
                                "l": bar.get("low"),
                                "c": bar.get("close"),
                                "v": bar.get("tick_volume", bar.get("volume")),
                            })
                    snapshot["data"].setdefault("history", {})[period] = {
                        "bars": compact,
                        "count": len(history),
                        "ok": bool(history),
                    }
                except Exception as e:
                    snapshot["data"].setdefault("history", {})[period] = {"error": str(e), "bars": []}

        # 3) Session/time context
        if "get_time_information" in tool_names:
            try:
                snapshot["data"]["time"] = await self._call_tool("get_time_information", {})
            except Exception as e:
                snapshot["data"]["time"] = {"error": str(e)}

        if "get_trading_account_info" in tool_names:
            try:
                snapshot["data"]["account"] = await self._call_tool("get_trading_account_info", {})
            except Exception as e:
                snapshot["data"]["account"] = {"error": str(e)}

        if not snapshot["data"]:
            snapshot["note"] = "No matching MCP market-data tools were called. The agent will analyze with assumptions only."
        return snapshot


async def fetch_mcp_snapshot(symbol: str) -> dict[str, Any]:
    client = MCPMarketDataClient()
    try:
        snap = await client.fetch_symbol_snapshot(symbol)
        # Surface SDK import issue as a note (fallback may still have worked)
        if _MCP_IMPORT_ERROR and snap.get("ok"):
            snap["note"] = (snap.get("note") or "") + f" (MCP Python SDK unavailable, used HTTP fallback: {_MCP_IMPORT_ERROR})"
        return snap
    except Exception as e:
        err = str(e)
        if _MCP_IMPORT_ERROR:
            err = f"{err} | MCP SDK import error: {_MCP_IMPORT_ERROR}"
        return {"ok": False, "symbol": symbol.upper(), "error": err, "data": {}}
