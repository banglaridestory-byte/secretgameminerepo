# SMC / ICT Trading Agent — Advanced Vercel Deployment

FastAPI dashboard with login-protected analysis, **MongoDB Atlas persistence**, **M3/M5 entry candles**, **auto-run every 3 or 5 minutes**, **Telegram signal alerts**, and a **signal performance ledger**. The root `index.py` is the Vercel entrypoint; do not add a catch-all rewrite to `/api/index` because that changes the request path and causes FastAPI 404 responses.

## What's included

- **Multi-timeframe analysis**: D1, H4, H1, M15, M5 and M3 OHLCV from Twelve Data. Twelve Data has no native `3min` interval, so M3 candles are aggregated from 1-minute candles in `src/twelve_data.py`.
- **Two-pass AI review**: DeepSeek produces a structured SMC/ICT plan, then independently audits it. Rejected or unverifiable setups are forced to `No Trade`.
- **MongoDB Atlas storage**: analyses, settings, watchlist, signals, notification log and scheduler state live in cloud collections (`analyses`, `settings`, `signals`, `notifications`, `state`, `counters`). Local runs fall back to SQLite when no URI is configured.
- **Auto-run engine**: choose 3 or 5 minutes and a watchlist (up to `MAX_AUTO_SYMBOLS`). The dashboard polls `/api/scheduler/poll` while open, or an external scheduler can call `/api/cron/tick`; the engine enforces your chosen interval. Locally a built-in asyncio loop checks every 20 seconds.
- **Telegram notifications**: bot token, chat ID, enable switch, "all analyses" vs "actionable signals only", minimum confidence filter, and a test-message button. Rejected / No Trade setups are never alerted.
- **Signal ledger & performance**: every actionable signal is saved with entry/SL/TP/R:R, then you can mark `win`, `loss` or `breakeven` with realized R. Dashboard shows win rate, cumulative R, average R and per-symbol breakdown.
- **Professional UI**: Dashboard, Automation, Performance, Notifications, History and Settings views with persistent status indicators.

## Deploy to Vercel

1. Push this folder to a private GitHub repo and import it into Vercel with this folder as the project root.
2. Add the environment variables below (Production and Preview as needed), then deploy. Redeploy after changing them.
3. Open the deployment URL, sign in, then go to **Settings** to confirm Atlas shows "Atlas connected" and to configure Telegram.

### Required environment variables

| Name | Value | Notes |
|---|---|---|
| `APP_SECRET` | Long random secret, 32+ chars | Signs session cookies |
| `SECURE_LOGINS` | `admin:your-strong-password` | Comma-separated `user:pass` pairs allowed |
| `TWELVE_DATA_API_KEY` | Your Twelve Data key | Needs intraday access (1min/5min) |
| `DEEPSEEK_API_KEY` | Your DeepSeek key | |
| `DEEPSEEK_MODEL` | `deepseek-chat` | |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | |
| `MONGODB_URI` | `mongodb+srv://...` | **See below** |
| `MONGODB_DB` | `banglaridestory` | Database name |
| `CRON_SECRET` | Long random secret | Vercel Cron sends `Authorization: Bearer <CRON_SECRET>` |

Optional: `TWELVE_DATA_BASE_URL`, `CACHE_TTL_SECONDS` (default 60), `MONGODB_TIMEOUT_MS` (default 8000), `MAX_AUTO_SYMBOLS` (default 5), `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `AUTO_RUN_ENABLED`, `AUTO_RUN_INTERVAL_MINUTES` (3 or 5), `NOTIFY_MODE`, `LOCAL_SCHEDULER`.

Generate secrets locally with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### MongoDB Atlas connection

The Atlas console URL (`cloud.mongodb.com/v2/<cluster-id>`) is **not** a connection string. In Atlas:

1. **Database → Connect → Drivers → Python → 3.6+** and copy the SRV URI.
2. Replace `<password>` with the real password, URL-encoding special characters: `@` becomes `%40`. For the DB user you provided, the password portion is `Amiya%401919`.
3. Set it as `MONGODB_URI` in Vercel. Never commit it to source.
4. Under **Network Access**, allow `0.0.0.0/0` (Vercel has dynamic egress IPs) or your deployed egress ranges.

For local development you can instead paste the URI into **Settings → Database → Connect & Verify**; it is saved to the gitignored `data/runtime_config.json`. Environment variables always take precedence.

### Telegram bot

1. Message **@BotFather** → `/newbot`, copy the token.
2. Add the bot to your chat/channel. For a channel, make it admin and use the channel's numeric ID (starts with `-100`).
3. Go to **Settings → Telegram Notifications**, paste token and chat ID, choose mode/filter, **Save Settings**, then **Send Test**.
4. Enable notifications and auto-run. Alerts arrive whenever a qualifying signal is generated.

### Scheduling notes

Vercel **Hobby** plans only support daily Cron Jobs, so `vercel.json` intentionally has no `crons` entry (a `* * * * *` schedule fails deployment). Two Hobby-compatible options remain:

1. **Browser polling (built in):** while the dashboard is open, it calls the session-protected `/api/scheduler/poll` endpoint once a minute. The engine compares the last run time with your 3/5-minute setting before doing any work.
2. **External scheduler (unattended):** call `POST /api/cron/tick` every minute from cron-job.org, GitHub Actions or similar with header `Authorization: Bearer <CRON_SECRET>`. The `api/cron/tick.py` function is deployed specifically for this path.

On a Vercel **Pro** plan you can optionally restore native cron by adding this to `vercel.json`:

```json
"crons": [{ "path": "/api/cron/tick", "schedule": "* * * * *" }]
```

Each cycle uses several Twelve Data and DeepSeek calls, so watch your API quotas. `maxDuration` is 60 seconds.

## Local run

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env   # then fill in your keys
uvicorn src.main:app --reload
```

## API overview

| Endpoint | Purpose |
|---|---|
| `POST /api/analyze` | Run one manual analysis; saves report + signal and sends Telegram if enabled |
| `GET /api/settings` / `POST /api/settings` | Read/update automation and notification settings (token masked) |
| `GET|POST /api/settings/database` | Inspect or set the MongoDB Atlas URI |
| `POST /api/settings/test-telegram` | Send a test message |
| `GET|POST|DELETE /api/watchlist` | Manage auto-run symbols |
| `GET /api/scheduler/status` | Current schedule state and last run |
| `POST /api/scheduler/run-now` | Force an immediate cycle |
| `POST /api/scheduler/poll` | Session-protected tick used by the dashboard |
| `GET|POST /api/cron/tick` | Cron entrypoint (requires `CRON_SECRET`) |
| `GET /api/signals`, `POST /api/signals/{id}/outcome` | Signal ledger and outcome tracking |
| `GET /api/stats` | Performance metrics |
| `GET /api/notifications` | Telegram send log |
| `GET /api/analyses`, `GET /api/analyses/{id}` | Analysis history |

## Security and trading limitations

- Keys and the MongoDB URI stay server-side; the browser only sees a masked URI and a "token set" flag.
- Session cookies are HTTPS-only on Vercel and signed with `APP_SECRET`. Add MFA/rate limiting before broad public exposure.
- DeepSeek verification is an AI review, not a guarantee. Never automate order execution from this output.
- Twelve Data symbol availability and intraday quotas depend on your plan. M3 is derived from 1-minute data, so 1-minute access is required.
- This tool is for education and analysis only, not financial advice.
