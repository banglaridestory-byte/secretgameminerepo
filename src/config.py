import json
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

# --- MongoDB Atlas ---------------------------------------------------------
# The SRV URI is read from the environment first. For local development it can
# also be saved via the Database settings screen into a gitignored runtime file.
RUNTIME_CONFIG_PATH = Path(_env("RUNTIME_CONFIG_PATH", str(BASE_DIR / "data" / "runtime_config.json")))
MONGODB_DB = _env("MONGODB_DB", "banglaridestory")
MONGODB_TIMEOUT_MS = max(1000, min(30000, int(_env("MONGODB_TIMEOUT_MS", "8000"))))
MONGODB_URI_ENV = _env("MONGODB_URI", "")
MAX_AUTO_SYMBOLS = max(1, min(10, int(_env("MAX_AUTO_SYMBOLS", "5"))))

# --- Automation / Telegram environment defaults ----------------------------
CRON_SECRET = _env("CRON_SECRET", "")
TELEGRAM_BOT_TOKEN_ENV = _env("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID_ENV = _env("TELEGRAM_CHAT_ID", "")
AUTO_RUN_ENABLED_DEFAULT = _env("AUTO_RUN_ENABLED", "false").lower() in {"1", "true", "yes", "on"}
AUTO_RUN_INTERVAL_DEFAULT = 5 if _env("AUTO_RUN_INTERVAL_MINUTES", "3").strip() == "5" else 3
NOTIFY_MODE_DEFAULT = _env("NOTIFY_MODE", "signals").strip().lower()
LOCAL_SCHEDULER = _env("LOCAL_SCHEDULER", "true").lower() in {"1", "true", "yes", "on"}

# Kept for the optional MCP client; empty values disable that client cleanly.
MCP_URL = _env("MCP_URL", "")
MCP_KEY = _env("MCP_KEY", "")


def _read_runtime_config() -> dict:
    try:
        data = json.loads(RUNTIME_CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_mongodb_uri() -> str:
    """Return the configured Atlas URI (env wins over the local runtime file)."""
    return MONGODB_URI_ENV or str(_read_runtime_config().get("mongodb_uri", "")).strip()


def save_mongodb_uri(uri: str) -> None:
    """Persist an Atlas URI for local development only. Never log or return it in full."""
    config = _read_runtime_config()
    config["mongodb_uri"] = uri.strip()
    RUNTIME_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    RUNTIME_CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding="utf-8")


def mask_uri(uri: str) -> str:
    """Mask credentials in a MongoDB URI so it is safe to display in the UI."""
    if not uri:
        return ""
    marker = "://"
    if marker not in uri:
        return "***"
    scheme, rest = uri.split(marker, 1)
    if "@" not in rest:
        return f"{scheme}://***"
    credentials, host = rest.rsplit("@", 1)
    user = credentials.split(":", 1)[0]
    return f"{scheme}://{user}:********@{host}"
