"""Autenticación local: usuarios, tokens de sesión y dependencias FastAPI."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status

from app.config import settings
from app.db import db_session
from app.security import generate_token, hash_password, verify_password

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
_VALID_ROLES = {"admin", "operator"}

_login_lock = threading.Lock()
_login_failures: dict[str, list[float]] = {}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def is_auth_enabled() -> bool:
    """Indirección para poder desactivar/activar auth en pruebas sin recargar módulos."""
    return settings.auth_enabled


def _user_public(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "username": str(row["username"]),
        "role": str(row["role"]),
        "active": bool(row["active"]),
    }


def list_users() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, username, role, active FROM users ORDER BY id"
        ).fetchall()
    return [_user_public(row) for row in rows]


def create_user(username: str, password: str, role: str) -> dict[str, Any]:
    username = username.strip()
    if not _USERNAME_RE.match(username):
        raise ValueError(
            "Usuario inválido: usa entre 3 y 32 caracteres (letras, números, ., _, -)."
        )
    if role not in _VALID_ROLES:
        raise ValueError("Rol inválido: usa 'admin' u 'operator'.")
    if len(password) < 6:
        raise ValueError("La contraseña debe tener al menos 6 caracteres.")
    now = utc_now().isoformat()
    with db_session() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO users(username, password_hash, role, active, created_at) "
                "VALUES (?, ?, ?, 1, ?)",
                (username, hash_password(password), role, now),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"El usuario '{username}' ya existe.") from exc
        row = conn.execute(
            "SELECT id, username, role, active FROM users WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return _user_public(row)


def authenticate(username: str, password: str) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, username, password_hash, role, active FROM users WHERE username = ?",
            (username.strip(),),
        ).fetchone()
    if row is None or not row["active"]:
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return _user_public(row)


def create_session_token(user_id: int, ttl_hours: int | None = None) -> tuple[str, str]:
    ttl = ttl_hours if ttl_hours is not None else settings.auth_token_ttl_hours
    now = utc_now()
    expires = now + timedelta(hours=ttl)
    token = generate_token()
    with db_session() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now.isoformat(),))
        conn.execute(
            "INSERT INTO auth_sessions(token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, now.isoformat(), expires.isoformat()),
        )
    return token, expires.isoformat()


def get_user_by_token(token: str) -> dict[str, Any] | None:
    if not token:
        return None
    now = utc_now().isoformat()
    with db_session() as conn:
        row = conn.execute(
            "SELECT u.id, u.username, u.role, u.active, s.expires_at "
            "FROM auth_sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token = ?",
            (token,),
        ).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= now or not row["active"]:
            conn.execute("DELETE FROM auth_sessions WHERE token = ?", (token,))
            return None
    return {
        "id": int(row["id"]),
        "username": str(row["username"]),
        "role": str(row["role"]),
        "active": bool(row["active"]),
    }


def revoke_token(token: str) -> None:
    if not token:
        return
    with db_session() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE token = ?", (token,))


def change_password(user_id: int, current_password: str, new_password: str) -> None:
    if len(new_password) < 6:
        raise ValueError("La nueva contraseña debe tener al menos 6 caracteres.")
    with db_session() as conn:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE id = ? AND active = 1", (user_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Usuario no encontrado.")
        if not verify_password(current_password, row["password_hash"]):
            raise ValueError("La contraseña actual no es correcta.")
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(new_password), user_id),
        )
        # Cierra otras sesiones activas del usuario
        conn.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))


# --- Límite de intentos de login (en memoria, por proceso) ---


def login_rate_limited(key: str) -> bool:
    now = time.monotonic()
    window = float(settings.login_window_seconds)
    with _login_lock:
        attempts = [ts for ts in _login_failures.get(key, []) if now - ts < window]
        _login_failures[key] = attempts
        return len(attempts) >= settings.login_max_attempts


def record_login_failure(key: str) -> None:
    with _login_lock:
        _login_failures.setdefault(key, []).append(time.monotonic())


def clear_login_failures(key: str) -> None:
    with _login_lock:
        _login_failures.pop(key, None)


# --- Dependencias FastAPI ---


def _extract_bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, credentials = header.partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return ""
    return credentials.strip()


def get_current_user(request: Request) -> dict[str, Any]:
    if not is_auth_enabled():
        return {"id": 0, "username": "local", "role": "admin", "active": True}
    token = _extract_bearer(request)
    user = get_user_by_token(token) if token else None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado. Inicia sesión para continuar.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_admin(
    user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> dict[str, Any]:
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requiere rol administrador.",
        )
    return user
