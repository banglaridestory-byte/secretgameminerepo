# SMC / ICT Trading Agent — Vercel deployment

FastAPI web app with a login-protected dashboard. The root `index.py` is the Vercel entrypoint; do not add a catch-all rewrite to `/api/index`, because that changes the request path and causes FastAPI 404 responses. Clicking **Run Analysis** fetches D1, H4, H1 and M15 OHLCV candles from Twelve Data, sends that snapshot to DeepSeek for an SMC/ICT analysis, then makes a second DeepSeek request to independently review the proposed setup. A rejected or unverifiable setup is forced to **No Trade**.

## Deploy to Vercel

1. Extract this ZIP and push the project folder to a private GitHub repository (or import it directly into Vercel).
2. In Vercel, choose **Add New → Project**, import the repository and keep the project root at this folder.
3. Add the environment variables below under **Project → Settings → Environment Variables**. Add them for Production (and Preview if you need preview deployments).
4. Deploy. After changing environment variables, redeploy the project.
5. Open the deployment URL. You should see the login screen. The root `index.py` exposes the FastAPI app directly; `vercel.json` intentionally has no catch-all rewrite.

### Vercel Environment Variables

| Name | Value | Required |
|---|---|---|
| `APP_SECRET` | Long random secret, 32+ characters | Yes |
| `SECURE_LOGINS` | `admin:your-strong-password` | Yes |
| `TWELVE_DATA_API_KEY` | Your Twelve Data API key | Yes |
| `DEEPSEEK_API_KEY` | Your DeepSeek API key | Yes |
| `DEEPSEEK_MODEL` | `deepseek-chat` (or a model enabled for your DeepSeek account) | Yes |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | Yes |
| `TWELVE_DATA_BASE_URL` | `https://api.twelvedata.com` | Yes |
| `CACHE_TTL_SECONDS` | `60` | Optional |

Example values (replace every placeholder):

```env
APP_SECRET=PASTE_A_LONG_RANDOM_SECRET_HERE
SECURE_LOGINS=admin:PASTE_A_LONG_UNIQUE_PASSWORD_HERE
TWELVE_DATA_API_KEY=PASTE_TWELVE_DATA_KEY_HERE
DEEPSEEK_API_KEY=PASTE_DEEPSEEK_KEY_HERE
DEEPSEEK_MODEL=deepseek-chat
DEEPSEEK_BASE_URL=https://api.deepseek.com
TWELVE_DATA_BASE_URL=https://api.twelvedata.com
CACHE_TTL_SECONDS=60
```

Generate a strong APP_SECRET locally with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

For multiple login users, `SECURE_LOGINS` supports comma-separated `username:password` pairs, e.g. `admin:longpass,trader:anotherlongpass`. Do not put commas in usernames/passwords. Keep all credentials private. Do not create a public default login.

## Local run

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn src.main:app --reload
```

Copy `.env.example` to `.env` and fill in your keys. For local login, `SECURE_LOGINS` can be set in `.env`.

## Flow

1. User signs in using `SECURE_LOGINS`.
2. User enters a Twelve Data symbol (e.g. `XAUUSD`, `EURUSD`, `BTCUSD`, or `XAU/USD`) and presses **Run Analysis**.
3. Backend fetches D1/H4/H1/M15 candle series from Twelve Data. If market data is unavailable, the run stops; DeepSeek is not asked to invent a setup.
4. DeepSeek produces structured SMC/ICT analysis.
5. DeepSeek performs a second-pass audit. `REJECT` or unavailable verification changes direction to `No Trade`; `CAUTION` adds a warning.
6. Result is returned to the dashboard.

## Important Vercel storage note

Vercel Functions have an ephemeral filesystem. The included SQLite history may work within a warm instance but is **not durable** and can disappear between invocations/deployments. Do not rely on it as permanent journal storage. For persistent history, connect a hosted Postgres provider (such as Neon or Supabase) and replace the SQLite layer. The core live analysis does not depend on history storage.

## Security and trading limitations

- API keys are read only on the server; never put them in frontend JavaScript or `NEXT_PUBLIC_*` variables.
- Session cookies are HTTPS-only on Vercel and use `APP_SECRET` for signing.
- Use a unique, strong login password. This is a simple single-tenant login, not a full enterprise identity system; add rate limiting / MFA before broad public exposure.
- DeepSeek verification is an AI review, not a mathematical guarantee or human approval. Do not automate order execution from this output. Check prices, spread, broker symbol mapping, and live chart conditions yourself.
- Twelve Data symbol availability, intervals, and API quotas depend on your plan. XAUUSD must be available on your Twelve Data account under the mapped symbol `XAU/USD`.
- This tool is for education and analysis only, not financial advice.
