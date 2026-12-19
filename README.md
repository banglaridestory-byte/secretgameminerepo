# SMC/ICT Trading Agent (DeepSeek + MCP)

A local, login-protected trading analysis web app that uses **DeepSeek** for SMC/ICT-style market structure analysis and connects to a local **MCP** server for market data context. Analyses are saved to a local SQLite database so you can review history.

## Features
- **SMC/ICT expert agent** (BOS/CHoCH, liquidity, OB/FVG/BPR, premium/discount, multi-timeframe alignment)
- **DeepSeek-powered** analysis (configurable model/base URL)
- **MCP integration** via Streamable HTTP (`/mcp`) with bearer key
- **Multi-timeframe output** (D1, H4, H1, M15) with **Entry / SL / TP / R:R / invalidation**
- **History storage** (SQLite) + detail view
- **Simple secure login** using `.securelogins` file (username:password per line)
- **Professional responsive UI** (works on desktop/mobile)

## Project Structure
```text
.
├── .env                  # Your API/MCP config (DO NOT COMMIT)
├── .securelogins         # Login credentials (DO NOT COMMIT)
├── requirements.txt
├── run.bat               # Windows launcher
├── data/
│   └── analyses.db       # Created automatically
└── src/
    ├── main.py           # FastAPI app + routes
    ├── agent.py          # DeepSeek prompt + analysis logic
    ├── mcp_client.py     # MCP client (tool discovery + snapshot fetch)
    ├── auth.py           # .securelogins auth
    ├── db.py             # SQLite storage
    ├── templates/
    │   ├── login.html
    │   └── index.html
    └── static/
        ├── styles.css
        └── app.js
```

## 1) Configure
Your `.env` is already created with the values you provided. You can edit it anytime:

```env
DEEPSEEK_API_KEY=...
DEEPSEEK_MODEL=deepseek-flash
DEEPSEEK_BASE_URL=https://api.deepseek.com
MCP_URL=http://127.0.0.1:22346/mcp
MCP_KEY=...
APP_SECRET=change-this-secret-in-production-9f3a7c2d
```

> Note: Make sure your DeepSeek model name is valid for your account (e.g. `deepseek-chat` or `deepseek-reasoner` depending on availability). If you get a model error, change `DEEPSEEK_MODEL` in `.env`.

## 2) Configure Login Users
Edit `.securelogins` (one user per line):

```text
admin:admin123
trader:strongpassword
```

To add/remove a user, just add/remove a line and save the file. Restart is not required.

## 3) Install & Run (Windows / PowerShell)
```powershell
cd C:\Users\amiya\TraderAgent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --reload
```

Or double-click `run.bat` (after creating the venv and installing deps once).

Then open: **http://127.0.0.1:8000**

Login with the credentials from `.securelogins` (default: `admin` / `admin123`).

## How MCP is used
The app connects to your MCP server at `MCP_URL` using the bearer `MCP_KEY`. It:
1. Lists available MCP tools
2. Calls common market-data tools (quote/candles/levels) if they exist
3. Passes the collected snapshot to the DeepSeek SMC/ICT agent for analysis

This makes the agent adaptable to different MCP tool names. If your MCP server uses custom tool names, the agent will still run, but you may want to add those names in `src/mcp_client.py`.

## API Endpoints (local)
- `GET /login` – login page
- `POST /login` – authenticate
- `POST /logout` – logout
- `GET /` – dashboard UI
- `POST /api/analyze` – run analysis (`{"symbol":"XAUUSD"}`)
- `GET /api/analyses` – history
- `GET /api/analyses/{id}` – detail

## Security Notes
- `.env` and `.securelogins` are git-ignored.
- Passwords in `.securelogins` are stored in plain text for simplicity (local use). For production, replace with hashed passwords.
- The app is intended for **local** use. Do not expose it publicly without adding proper auth hardening, HTTPS, and secret management.

## Disclaimer
This tool is for educational/analytical purposes only and is **not financial advice**. Trading involves risk.
