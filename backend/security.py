"""Password hashing and opaque, expiring bearer sessions."""
import hashlib
import hmac
import secrets
import time

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select, update, exists
from sqlalchemy.orm import Session

from .db import LoginSession, User, DisabledUser

ITERATIONS = 600_000
bearer = HTTPBearer(auto_error=False)
SESSION_COOKIE = "helpdesk_session"
SESSION_SECONDS = 8 * 3600


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return salt.hex() + ":" + digest.hex()


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, expected = stored.split(":")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS)
        return hmac.compare_digest(digest.hex(), expected)
    except ValueError:
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def get_db(request: Request):
    with request.app.state.sessions() as session:
        yield session


def session_token(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is not None:
        return credentials.credentials
    token = request.cookies.get(SESSION_COOKIE)
    if token and request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("X-HelpDesk-Request") != "1" or request.headers.get("Sec-Fetch-Site") == "cross-site":
            raise HTTPException(403, "Origem da solicitação não autorizada.")
    return token


def current_user(token: str | None = Depends(session_token),
                 db: Session = Depends(get_db)) -> User:
    if not token or len(token) > 200:
        raise HTTPException(401, "Faça login.", headers={"WWW-Authenticate": "Bearer"})
    record = db.get(LoginSession, token_hash(token))
    if not record or record.expires_at <= int(time.time()):
        raise HTTPException(401, "Sessão inválida ou expirada.", headers={"WWW-Authenticate": "Bearer"})
    user = db.get(User, record.user_id)
    if not user or db.get(DisabledUser, user.id) is not None:
        raise HTTPException(401, "Sessão inválida.")
    return user


def admin_user(user: User = Depends(current_user)):
    if user.role != "admin":
        raise HTTPException(403, "Acesso restrito à administração.")
    return user


def write_user(user: User = Depends(current_user),
               token: str | None = Depends(session_token),
               db: Session = Depends(get_db)):
    # Serialize privileged mutations with session revocation and role changes.
    # Recheck the acting session and role under SQLite's writer lock.
    valid_session = exists(select(LoginSession.token_hash).where(
        LoginSession.token_hash == token_hash(token),
        LoginSession.user_id == user.id,
        LoginSession.expires_at > int(time.time())))
    changed = db.execute(update(User).where(
        User.id == user.id, User.role == user.role,
        ~exists(select(DisabledUser.user_id).where(DisabledUser.user_id == user.id)),
        valid_session).values(role=User.role).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        raise HTTPException(401, "Sessão inválida ou expirada.")
    return user


def write_admin(user: User = Depends(write_user)):
    if user.role != "admin":
        raise HTTPException(403, "Acesso restrito à administração.")
    return user
