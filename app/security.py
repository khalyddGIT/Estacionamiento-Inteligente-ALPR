"""Primitivas de seguridad sin dependencias externas (hash de contraseñas y tokens)."""

from __future__ import annotations

import hashlib
import hmac
import secrets

_PBKDF2_ITERATIONS = 260_000
_SALT_BYTES = 16


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    """Genera un hash PBKDF2-SHA256 con sal aleatoria en formato autodescriptivo."""
    if not password:
        raise ValueError("La contraseña no puede estar vacía.")
    salt_bytes = salt if salt is not None else secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt_bytes, _PBKDF2_ITERATIONS
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt_bytes.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Compara una contraseña contra un hash almacenado en tiempo constante."""
    if not password or not stored_hash:
        return False
    try:
        algorithm, iterations_raw, salt_hex, digest_hex = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_raw)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(candidate, expected)


def generate_token(nbytes: int = 32) -> str:
    """Genera un token opaco URL-safe para sesiones de autenticación."""
    return secrets.token_urlsafe(nbytes)
