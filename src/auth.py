import secrets
from typing import Optional
from src.config import settings


def _parse_logins() -> dict[str, str]:
    users: dict[str, str] = {}

    if settings.SECURE_LOGINS_PATH.exists():
        text = settings.SECURE_LOGINS_PATH.read_text(encoding="utf-8-sig", errors="ignore")
        for raw in text.splitlines():
            line = raw.strip().lstrip("\ufeff")
            if not line or line.startswith("#") or ":" not in line:
                continue
            username, password = line.split(":", 1)
            if username.strip():
                users[username.strip()] = password.strip()

    if not users and settings.SECURE_LOGINS_ENV:
        entries = settings.SECURE_LOGINS_ENV.replace("\n", ",").split(",")
        for entry in entries:
            item = entry.strip()
            if ":" not in item:
                continue
            username, password = item.split(":", 1)
            if username.strip():
                users[username.strip()] = password.strip()

    return users


def verify_user(username: str, password: str) -> bool:
    users = _parse_logins()
    expected = users.get(username)
    if expected is None:
        return False
    return secrets.compare_digest(expected, password)


def get_user(username: str) -> Optional[dict]:
    users = _parse_logins()
    if username in users:
        return {"username": username}
    return None
