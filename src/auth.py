import secrets
from typing import Optional
from .config import SECURE_LOGINS_PATH


def _parse_logins() -> dict[str, str]:
    users: dict[str, str] = {}
    if not SECURE_LOGINS_PATH.exists():
        return users
    # Use utf-8-sig to tolerate Windows BOM (common with PowerShell/Notepad saves).
    try:
        text = SECURE_LOGINS_PATH.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = SECURE_LOGINS_PATH.read_text(encoding="utf-8", errors="ignore")
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#") or ":" not in line:
            continue
        username, password = line.split(":", 1)
        username = username.strip()
        password = password.strip()
        if username:
            users[username] = password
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
