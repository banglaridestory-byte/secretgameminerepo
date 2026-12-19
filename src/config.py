import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    TWELVE_DATA_API_KEY: str = os.getenv("TWELVE_DATA_API_KEY", "")
    TWELVE_DATA_BASE_URL: str = "https://api.twelvedata.com"
    DEFAULT_INTERVAL: str = os.getenv("TWELVE_DATA_INTERVAL", "1h")
    CACHE_TTL_SECONDS: int = int(os.getenv("CACHE_TTL_SECONDS", "60"))
    APP_SECRET: str = os.getenv("APP_SECRET", "change-me-in-vercel")
    DB_PATH: str = os.getenv("DB_PATH", "/tmp/analyses.db")


settings = Settings()
