import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings:
    TWELVE_DATA_API_KEY: str = os.getenv("TWELVE_DATA_API_KEY", "").strip()
    TWELVE_DATA_BASE_URL: str = "https://api.twelvedata.com"
    DEFAULT_INTERVAL: str = os.getenv("TWELVE_DATA_INTERVAL", "1h").strip()
    CACHE_TTL_SECONDS: int = int(os.getenv("CACHE_TTL_SECONDS", "60"))
    APP_SECRET: str = os.getenv("APP_SECRET", "change-me-in-vercel").strip()
    SECURE_LOGINS_PATH: Path = Path(os.getenv("SECURE_LOGINS_PATH", str(BASE_DIR / ".securelogins")))
    SECURE_LOGINS_ENV: str = os.getenv("SECURE_LOGINS", "").strip()
    DB_PATH: str = os.getenv("DB_PATH", "/tmp/analyses.db")


settings = Settings()
