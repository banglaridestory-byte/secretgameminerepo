import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)


def _env(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value is None:
        value = os.getenv("\ufeff" + name)
    if value is None:
        return default
    value = value.strip()
    return value if value != "" else default


DEEPSEEK_API_KEY = _env("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = _env("DEEPSEEK_MODEL", "deepseek-chat")
DEEPSEEK_BASE_URL = _env("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")

TWELVE_DATA_API_KEY = _env("TWELVE_DATA_API_KEY", "")
TWELVE_DATA_BASE_URL = _env("TWELVE_DATA_BASE_URL", "https://api.twelvedata.com").rstrip("/")
TWELVE_DATA_CACHE_TTL = max(0, min(300, int(_env("CACHE_TTL_SECONDS", "60"))))

APP_SECRET = _env("APP_SECRET", "")
if not APP_SECRET and os.getenv("VERCEL"):
    raise RuntimeError("APP_SECRET must be set in Vercel Environment Variables")
APP_SECRET = APP_SECRET or "local-development-only-change-this-secret"
SECURE_LOGINS_PATH = Path(_env("SECURE_LOGINS_PATH", str(BASE_DIR / ".securelogins")))
SECURE_LOGINS_ENV = _env("SECURE_LOGINS", "")

_default_db = "/tmp/analyses.db" if os.getenv("VERCEL") else str(BASE_DIR / "data" / "analyses.db")
DB_PATH = Path(_env("DB_PATH", _default_db))
