import hashlib
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import JWT_ALG, JWT_HOURS, JWT_SECRET
from .db import get_db, row

bearer = HTTPBearer(auto_error=False)
PRIVATE_USER_FIELDS = ("password_hash", "token_version")


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def create_token(user_id: int, token_version: int = 0) -> tuple[str, str]:
    exp = datetime.now(timezone.utc) + timedelta(hours=JWT_HOURS)
    tok = jwt.encode({"sub": str(user_id), "ver": int(token_version or 0), "exp": exp}, JWT_SECRET, algorithm=JWT_ALG)
    return tok, exp.isoformat(timespec="seconds")


def public_user(u: dict) -> dict:
    u = dict(u)
    for k in PRIVATE_USER_FIELDS:
        u.pop(k, None)
    return u


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    try:
        payload = jwt.decode(cred.credentials, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired session - please log in again")
    with get_db() as con:
        u = row(con.execute("SELECT * FROM users WHERE id=?", (int(payload["sub"]),)).fetchone())
    if not u:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
    if int(payload.get("ver", 0)) != int(u.get("token_version") or 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session was signed out - please log in again")
    return public_user(u)
