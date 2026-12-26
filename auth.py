from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from aiohttp import web

from backend import db

COOKIE_NAME = "session_token"
SESSION_MAX_AGE_SECONDS = 14 * 86400
PBKDF2_ITERATIONS = 200_000


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime | None = None) -> str:
    return (dt or utc_now()).isoformat()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, salt_hex, expected_hex = stored_hash.split("$", 2)
    except ValueError:
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    try:
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return hmac.compare_digest(actual, expected)


def create_session(conn: sqlite3.Connection, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    now = utc_now()
    expires = now + timedelta(seconds=SESSION_MAX_AGE_SECONDS)
    conn.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token, user_id, iso_utc(now), iso_utc(expires)),
    )
    return token


def delete_session(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def get_user_from_request(request: web.Request) -> dict[str, Any] | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None

    conn = db.get_db()
    try:
        row = conn.execute(
            """
            SELECT u.id, u.name, u.email, u.role, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if not row:
            return None

        try:
            expires_at = datetime.fromisoformat(row["expires_at"])
        except ValueError:
            delete_session(conn, token)
            conn.commit()
            return None

        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if expires_at <= utc_now():
            delete_session(conn, token)
            conn.commit()
            return None

        return {
            "id": row["id"],
            "name": row["name"],
            "email": row["email"],
            "role": row["role"],
        }
    finally:
        conn.close()


def _json_error(status: int, message: str) -> web.HTTPException:
    body = json.dumps({"error": message}, ensure_ascii=False)
    if status == 401:
        return web.HTTPUnauthorized(text=body, content_type="application/json")
    if status == 403:
        return web.HTTPForbidden(text=body, content_type="application/json")
    return web.HTTPException(text=body, content_type="application/json")


def require_user(request: web.Request) -> dict[str, Any]:
    user = get_user_from_request(request)
    if not user:
        raise _json_error(401, "Vui lòng đăng nhập để tiếp tục.")
    return user


def require_teacher(request: web.Request) -> dict[str, Any]:
    user = require_user(request)
    if user["role"] != "teacher":
        raise _json_error(403, "Chức năng này chỉ dành cho tài khoản Giáo viên.")
    return user


def is_https_request(request: web.Request) -> bool:
    if request.scheme == "https":
        return True
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "")
    return forwarded_proto.split(",")[0].strip().lower() == "https"


def set_session_cookie(
    response: web.StreamResponse, token: str, secure: bool = False
) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        samesite="Lax",
        secure=secure,
        path="/",
        max_age=SESSION_MAX_AGE_SECONDS,
    )


def clear_session_cookie(response: web.StreamResponse) -> None:
    response.del_cookie(COOKIE_NAME, path="/")
