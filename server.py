from __future__ import annotations

import hmac
import json
import os
import re
import sqlite3
import tempfile
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

from aiohttp import web

from backend import auth, db, parsers, seed, storage

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # 500 MB

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def json_response(data: Any, status: int = 200) -> web.Response:
    return web.Response(
        text=json.dumps(data, ensure_ascii=False),
        status=status,
        content_type="application/json",
    )


def make_content_disposition(disposition: str, original_name: str) -> str:
    clean_name = Path(original_name).name.replace("\r", "").replace("\n", "") or "file"
    ascii_fallback = re.sub(r"[^A-Za-z0-9._-]", "_", clean_name)
    if not ascii_fallback.strip("_."):
        ascii_fallback = "file"
    utf8_quoted = urllib.parse.quote(clean_name, safe="")
    return f"{disposition}; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_quoted}"


def _file_summary(row: sqlite3.Row | None, prefix: str) -> dict[str, Any] | None:
    if row is None or row[f"{prefix}_id"] is None:
        return None
    file_id = row[f"{prefix}_id"]
    ext = Path(row[f"{prefix}_original_name"]).suffix.lower()
    return {
        "id": file_id,
        "kind": row[f"{prefix}_kind"],
        "original_name": row[f"{prefix}_original_name"],
        "mime_type": row[f"{prefix}_mime_type"],
        "size_bytes": row[f"{prefix}_size_bytes"],
        "ext": ext,
        "media_type": parsers.get_media_type(ext),
        "view_url": f"/api/files/{file_id}/view",
        "download_url": f"/api/files/{file_id}/download",
    }


def _file_detail(row: sqlite3.Row | None, prefix: str) -> dict[str, Any] | None:
    summary = _file_summary(row, prefix)
    if summary is None:
        return None
    summary["extracted_text"] = row[f"{prefix}_extracted_text"]
    summary["extracted_html"] = row[f"{prefix}_extracted_html"]
    return summary


def _safe_unlink(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


async def _cleanup_uploaded_infos(infos: list[dict[str, Any]]) -> None:
    for info in infos:
        await storage.delete_file(
            info["storage_backend"], info["kind"], info["stored_name"]
        )


async def _read_json_body(request: web.Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


async def _save_uploaded_part(
    field, kind: str, allowed_exts: set[str]
) -> dict[str, Any]:
    raw_name = (field.filename or "").strip()
    if "%" in raw_name:
        try:
            decoded_name = urllib.parse.unquote(raw_name, encoding="utf-8", errors="strict")
            if decoded_name != raw_name:
                raw_name = decoded_name
        except UnicodeDecodeError:
            pass
    original_name = Path(raw_name).name.strip()
    if not original_name:
        raise ValueError("Tên file tải lên không hợp lệ.")
    ext = Path(original_name).suffix.lower()
    if ext not in allowed_exts:
        allowed_str = ", ".join(sorted(allowed_exts))
        raise ValueError(
            f"Định dạng file '{ext or 'không xác định'}' không được hỗ trợ cho {kind}. "
            f"Chỉ chấp nhận: {allowed_str}."
        )

    stored_name = f"{uuid.uuid4().hex}{ext}"
    mime_type = parsers.get_mime_type(ext, kind)
    total_bytes = 0

    tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
    temp_path = Path(tmp_file.name)
    tmp_file.close()

    try:
        with temp_path.open("wb") as out_f:
            while True:
                chunk = await field.read_chunk(65536)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_UPLOAD_BYTES:
                    raise ValueError("Dung lượng file vượt quá giới hạn 500 MB.")
                out_f.write(chunk)

        if total_bytes == 0:
            raise ValueError(f"File '{original_name}' đang trống (0 byte).")

        extracted_text = ""
        extracted_html = ""
        if ext in parsers.DOC_EXTS:
            extracted_text, extracted_html = parsers.extract_document_content(temp_path, ext)

        storage_backend = await storage.upload_file(
            temp_path, kind, stored_name, mime_type
        )
    finally:
        _safe_unlink(temp_path)

    return {
        "kind": kind,
        "original_name": original_name,
        "stored_name": stored_name,
        "mime_type": mime_type,
        "size_bytes": total_bytes,
        "storage_backend": storage_backend,
        "extracted_text": extracted_text,
        "extracted_html": extracted_html,
    }


def _insert_file(conn: sqlite3.Connection, info: dict[str, Any]) -> int:
    cur = conn.execute(
        """
        INSERT INTO files
            (kind, original_name, stored_name, mime_type, size_bytes, storage_backend,
             extracted_text, extracted_html, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            info["kind"],
            info["original_name"],
            info["stored_name"],
            info["mime_type"],
            info["size_bytes"],
            info.get("storage_backend", "local"),
            info["extracted_text"],
            info["extracted_html"],
            auth.iso_utc(),
        ),
    )
    return int(cur.lastrowid)


def _delete_file_record(
    conn: sqlite3.Connection, file_id: int | None
) -> tuple[str, str, str] | None:
    if not file_id:
        return None
    row = conn.execute(
        "SELECT storage_backend, kind, stored_name FROM files WHERE id = ?", (file_id,)
    ).fetchone()
    if not row:
        return None
    conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
    return (row["storage_backend"], row["kind"], row["stored_name"])


# --- Handlers ---


async def handle_index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC_DIR / "index.html")


async def handle_health(request: web.Request) -> web.Response:
    return json_response({"status": "ok", "storage": storage.storage_mode()})


async def handle_config(request: web.Request) -> web.Response:
    invite_required = bool(os.environ.get("TEACHER_INVITE_CODE", "").strip())
    return json_response(
        {
            "teacher_invite_required": invite_required,
            "storage_mode": storage.storage_mode(),
        }
    )


async def handle_register(request: web.Request) -> web.Response:
    data = await _read_json_body(request)
    name = str(data.get("name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    role = str(data.get("role") or "student").strip().lower()
    invite_code = str(data.get("invite_code") or "").strip()

    if len(name) < 2:
        return json_response({"error": "Vui lòng nhập họ tên (ít nhất 2 ký tự)."}, 400)
    if not EMAIL_RE.match(email):
        return json_response({"error": "Địa chỉ email không hợp lệ."}, 400)
    if len(password) < 6:
        return json_response({"error": "Mật khẩu cần ít nhất 6 ký tự."}, 400)
    if role not in {"teacher", "student"}:
        return json_response({"error": "Vai trò không hợp lệ."}, 400)

    required_code = os.environ.get("TEACHER_INVITE_CODE", "").strip()
    if role == "teacher" and required_code:
        if not hmac.compare_digest(invite_code, required_code):
            return json_response({"error": "Mã mời giáo viên không chính xác."}, 403)

    conn = db.get_db()
    try:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            return json_response({"error": "Email này đã được đăng ký."}, 409)

        cur = conn.execute(
            "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (name, email, auth.hash_password(password), role, auth.iso_utc()),
        )
        user_id = int(cur.lastrowid)
        token = auth.create_session(conn, user_id)
        conn.commit()
    finally:
        conn.close()

    resp = json_response(
        {"user": {"id": user_id, "name": name, "email": email, "role": role}}, status=201
    )
    auth.set_session_cookie(resp, token, secure=auth.is_https_request(request))
    return resp


async def handle_login(request: web.Request) -> web.Response:
    data = await _read_json_body(request)
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")

    if not email or not password:
        return json_response({"error": "Vui lòng nhập email và mật khẩu."}, 400)

    conn = db.get_db()
    try:
        row = conn.execute(
            "SELECT id, name, email, password_hash, role FROM users WHERE email = ?",
            (email,),
        ).fetchone()
        if not row or not auth.verify_password(password, row["password_hash"]):
            return json_response({"error": "Email hoặc mật khẩu không chính xác."}, 401)

        token = auth.create_session(conn, int(row["id"]))
        conn.commit()
        user = {
            "id": row["id"],
            "name": row["name"],
            "email": row["email"],
            "role": row["role"],
        }
    finally:
        conn.close()

    resp = json_response({"user": user})
    auth.set_session_cookie(resp, token, secure=auth.is_https_request(request))
    return resp


async def handle_logout(request: web.Request) -> web.Response:
    token = request.cookies.get(auth.COOKIE_NAME)
    if token:
        conn = db.get_db()
        try:
            auth.delete_session(conn, token)
            conn.commit()
        finally:
            conn.close()
    resp = json_response({"ok": True})
    auth.clear_session_cookie(resp)
    return resp


async def handle_me(request: web.Request) -> web.Response:
    user = auth.get_user_from_request(request)
    return json_response({"user": user})


def _lesson_base_select(include_content: bool = False) -> str:
    extra_cols = ""
    if include_content:
        extra_cols = """
            lf.extracted_text AS lf_extracted_text, lf.extracted_html AS lf_extracted_html,
            gf.extracted_text AS gf_extracted_text, gf.extracted_html AS gf_extracted_html,
        """
    return f"""
        SELECT
            l.id, l.teacher_id, l.title, l.description, l.topic, l.level,
            l.reading_notes, l.lecture_file_id, l.audio_file_id, l.guide_file_id,
            l.created_at, l.updated_at,
            u.name AS teacher_name,
            lf.id AS lf_id, lf.kind AS lf_kind, lf.original_name AS lf_original_name,
            lf.mime_type AS lf_mime_type, lf.size_bytes AS lf_size_bytes,
            af.id AS af_id, af.kind AS af_kind, af.original_name AS af_original_name,
            af.mime_type AS af_mime_type, af.size_bytes AS af_size_bytes,
            gf.id AS gf_id, gf.kind AS gf_kind, gf.original_name AS gf_original_name,
            gf.mime_type AS gf_mime_type, gf.size_bytes AS gf_size_bytes,
            {extra_cols}
            COALESCE(p.completed, 0) AS completed,
            COALESCE(p.notes, '') AS progress_notes,
            COALESCE(p.last_position_sec, 0) AS last_position_sec
        FROM lessons l
        JOIN users u ON u.id = l.teacher_id
        LEFT JOIN files lf ON lf.id = l.lecture_file_id
        LEFT JOIN files af ON af.id = l.audio_file_id
        LEFT JOIN files gf ON gf.id = l.guide_file_id
        LEFT JOIN student_progress p ON p.lesson_id = l.id AND p.user_id = ?
    """


async def handle_list_lessons(request: web.Request) -> web.Response:
    user = auth.require_user(request)
    q = (request.query.get("q") or "").strip().lower()
    level = (request.query.get("level") or "").strip()
    topic = (request.query.get("topic") or "").strip()

    sql = _lesson_base_select(include_content=False) + " WHERE 1=1"
    params: list[Any] = [user["id"]]

    if level and level != "all":
        sql += " AND l.level = ?"
        params.append(level)
    if topic and topic != "all":
        sql += " AND l.topic = ?"
        params.append(topic)
    if q:
        sql += " AND (LOWER(l.title) LIKE ? OR LOWER(l.description) LIKE ? OR LOWER(l.topic) LIKE ?)"
        like = f"%{q}%"
        params.extend([like, like, like])

    sql += " ORDER BY l.created_at DESC, l.id DESC"

    conn = db.get_db()
    try:
        rows = conn.execute(sql, params).fetchall()
        topics_rows = conn.execute(
            "SELECT DISTINCT topic FROM lessons ORDER BY topic"
        ).fetchall()
    finally:
        conn.close()

    lessons = []
    for row in rows:
        lessons.append(
            {
                "id": row["id"],
                "teacher_id": row["teacher_id"],
                "teacher_name": row["teacher_name"],
                "title": row["title"],
                "description": row["description"],
                "topic": row["topic"],
                "level": row["level"],
                "reading_notes": row["reading_notes"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "lecture_file": _file_summary(row, "lf"),
                "audio_file": _file_summary(row, "af"),
                "guide_file": _file_summary(row, "gf"),
                "completed": bool(row["completed"]),
                "can_edit": user["role"] == "teacher" and row["teacher_id"] == user["id"],
            }
        )

    return json_response(
        {
            "lessons": lessons,
            "topics": [r["topic"] for r in topics_rows if r["topic"]],
        }
    )


async def handle_get_lesson(request: web.Request) -> web.Response:
    user = auth.require_user(request)
    try:
        lesson_id = int(request.match_info["id"])
    except ValueError:
        return json_response({"error": "ID bài học không hợp lệ."}, 400)

    sql = _lesson_base_select(include_content=True) + " WHERE l.id = ?"
    conn = db.get_db()
    try:
        row = conn.execute(sql, (user["id"], lesson_id)).fetchone()
    finally:
        conn.close()

    if not row:
        return json_response({"error": "Không tìm thấy bài học."}, 404)

    return json_response(
        {
            "lesson": {
                "id": row["id"],
                "teacher_id": row["teacher_id"],
                "teacher_name": row["teacher_name"],
                "title": row["title"],
                "description": row["description"],
                "topic": row["topic"],
                "level": row["level"],
                "reading_notes": row["reading_notes"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "lecture_file": _file_detail(row, "lf"),
                "audio_file": _file_summary(row, "af"),
                "guide_file": _file_detail(row, "gf"),
                "can_edit": user["role"] == "teacher" and row["teacher_id"] == user["id"],
                "progress": {
                    "completed": bool(row["completed"]),
                    "notes": row["progress_notes"],
                    "last_position_sec": float(row["last_position_sec"] or 0),
                },
            }
        }
    )


async def _parse_lesson_form(
    request: web.Request,
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    fields: dict[str, str] = {}
    uploaded: dict[str, dict[str, Any]] = {}

    try:
        if request.content_type.startswith("multipart/"):
            reader = await request.multipart()
            while True:
                part = await reader.next()
                if part is None:
                    break
                name = part.name or ""
                if name in {"lecture_file", "audio_file", "guide_file"}:
                    if part.filename:
                        if name == "lecture_file":
                            info = await _save_uploaded_part(
                                part, "lecture", parsers.LECTURE_EXTS
                            )
                        elif name == "audio_file":
                            info = await _save_uploaded_part(
                                part, "audio", parsers.MEDIA_EXTS
                            )
                        else:
                            info = await _save_uploaded_part(
                                part, "guide", parsers.GUIDE_EXTS
                            )
                        if name in uploaded:
                            await storage.delete_file(
                                uploaded[name]["storage_backend"],
                                uploaded[name]["kind"],
                                uploaded[name]["stored_name"],
                            )
                        uploaded[name] = info
                else:
                    fields[name] = (await part.text()).strip()
        else:
            raw = await _read_json_body(request)
            for key, value in raw.items():
                fields[key] = str(value).strip() if value is not None else ""
    except Exception:
        await _cleanup_uploaded_infos(list(uploaded.values()))
        raise

    return fields, uploaded


async def handle_create_lesson(request: web.Request) -> web.Response:
    user = auth.require_teacher(request)
    try:
        fields, uploaded = await _parse_lesson_form(request)
    except ValueError as exc:
        return json_response({"error": str(exc)}, 400)
    except RuntimeError as exc:
        return json_response({"error": str(exc)}, 502)

    title = fields.get("title", "").strip()
    description = fields.get("description", "").strip()
    topic = fields.get("topic", "Giao tiếp").strip() or "Giao tiếp"
    level = fields.get("level", "Lớp 1").strip() or "Lớp 1"
    reading_notes = fields.get("reading_notes", "").strip()

    if not title:
        await _cleanup_uploaded_infos(list(uploaded.values()))
        return json_response({"error": "Vui lòng nhập tiêu đề bài giảng."}, 400)

    if not uploaded and not reading_notes:
        return json_response(
            {
                "error": "Vui lòng tải lên ít nhất một file (bài giảng / âm thanh / hướng dẫn đọc) hoặc nhập hướng dẫn đọc."
            },
            400,
        )

    now = auth.iso_utc()
    conn = db.get_db()
    try:
        lecture_id = (
            _insert_file(conn, uploaded["lecture_file"])
            if "lecture_file" in uploaded
            else None
        )
        audio_id = (
            _insert_file(conn, uploaded["audio_file"])
            if "audio_file" in uploaded
            else None
        )
        guide_id = (
            _insert_file(conn, uploaded["guide_file"])
            if "guide_file" in uploaded
            else None
        )

        cur = conn.execute(
            """
            INSERT INTO lessons
                (teacher_id, title, description, topic, level, reading_notes,
                 lecture_file_id, audio_file_id, guide_file_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user["id"],
                title,
                description,
                topic,
                level,
                reading_notes,
                lecture_id,
                audio_id,
                guide_id,
                now,
                now,
            ),
        )
        lesson_id = int(cur.lastrowid)
        conn.commit()
    except Exception:
        conn.rollback()
        await _cleanup_uploaded_infos(list(uploaded.values()))
        raise
    finally:
        conn.close()

    return json_response({"id": lesson_id, "message": "Đã tạo bài giảng thành công."}, 201)


async def handle_update_lesson(request: web.Request) -> web.Response:
    user = auth.require_teacher(request)
    try:
        lesson_id = int(request.match_info["id"])
    except ValueError:
        return json_response({"error": "ID bài học không hợp lệ."}, 400)

    conn = db.get_db()
    try:
        existing = conn.execute(
            "SELECT * FROM lessons WHERE id = ?", (lesson_id,)
        ).fetchone()
    finally:
        conn.close()

    if not existing:
        return json_response({"error": "Không tìm thấy bài học."}, 404)
    if existing["teacher_id"] != user["id"]:
        return json_response({"error": "Bạn chỉ có thể chỉnh sửa bài giảng do mình tạo."}, 403)

    try:
        fields, uploaded = await _parse_lesson_form(request)
    except ValueError as exc:
        return json_response({"error": str(exc)}, 400)
    except RuntimeError as exc:
        return json_response({"error": str(exc)}, 502)

    title = fields.get("title", existing["title"]).strip()
    if not title:
        await _cleanup_uploaded_infos(list(uploaded.values()))
        return json_response({"error": "Tiêu đề bài giảng không được để trống."}, 400)

    description = fields.get("description", existing["description"]).strip()
    topic = fields.get("topic", existing["topic"]).strip() or "Giao tiếp"
    level = fields.get("level", existing["level"]).strip() or "Lớp 1"
    reading_notes = fields.get("reading_notes", existing["reading_notes"]).strip()

    old_files_to_delete: list[tuple[str, str, str]] = []
    conn = db.get_db()
    try:
        slot_ids = {
            "lecture_file_id": existing["lecture_file_id"],
            "audio_file_id": existing["audio_file_id"],
            "guide_file_id": existing["guide_file_id"],
        }
        slot_map = [
            ("lecture_file", "remove_lecture", "lecture_file_id"),
            ("audio_file", "remove_audio", "audio_file_id"),
            ("guide_file", "remove_guide", "guide_file_id"),
        ]

        for upload_key, remove_key, col_name in slot_map:
            if upload_key in uploaded:
                old_id = slot_ids[col_name]
                slot_ids[col_name] = _insert_file(conn, uploaded[upload_key])
                if old_id:
                    old_ref = _delete_file_record(conn, old_id)
                    if old_ref:
                        old_files_to_delete.append(old_ref)
            elif fields.get(remove_key, "").lower() in {"1", "true", "yes"}:
                old_id = slot_ids[col_name]
                slot_ids[col_name] = None
                if old_id:
                    old_ref = _delete_file_record(conn, old_id)
                    if old_ref:
                        old_files_to_delete.append(old_ref)

        conn.execute(
            """
            UPDATE lessons
            SET title = ?, description = ?, topic = ?, level = ?, reading_notes = ?,
                lecture_file_id = ?, audio_file_id = ?, guide_file_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                title,
                description,
                topic,
                level,
                reading_notes,
                slot_ids["lecture_file_id"],
                slot_ids["audio_file_id"],
                slot_ids["guide_file_id"],
                auth.iso_utc(),
                lesson_id,
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        await _cleanup_uploaded_infos(list(uploaded.values()))
        raise
    finally:
        conn.close()

    for backend, kind, stored_name in old_files_to_delete:
        await storage.delete_file(backend, kind, stored_name)

    return json_response({"id": lesson_id, "message": "Đã cập nhật bài giảng."})


async def handle_delete_lesson(request: web.Request) -> web.Response:
    user = auth.require_teacher(request)
    try:
        lesson_id = int(request.match_info["id"])
    except ValueError:
        return json_response({"error": "ID bài học không hợp lệ."}, 400)

    files_to_delete: list[tuple[str, str, str]] = []
    conn = db.get_db()
    try:
        row = conn.execute(
            "SELECT teacher_id, lecture_file_id, audio_file_id, guide_file_id FROM lessons WHERE id = ?",
            (lesson_id,),
        ).fetchone()
        if not row:
            return json_response({"error": "Không tìm thấy bài học."}, 404)
        if row["teacher_id"] != user["id"]:
            return json_response({"error": "Bạn chỉ có thể xóa bài giảng do mình tạo."}, 403)

        conn.execute("DELETE FROM lessons WHERE id = ?", (lesson_id,))
        for col in ("lecture_file_id", "audio_file_id", "guide_file_id"):
            old_ref = _delete_file_record(conn, row[col])
            if old_ref:
                files_to_delete.append(old_ref)
        conn.commit()
    finally:
        conn.close()

    for backend, kind, stored_name in files_to_delete:
        await storage.delete_file(backend, kind, stored_name)

    return json_response({"ok": True, "message": "Đã xóa bài giảng."})


async def _serve_file(request: web.Request, disposition: str) -> web.StreamResponse:
    auth.require_user(request)
    try:
        file_id = int(request.match_info["id"])
    except ValueError:
        return json_response({"error": "ID file không hợp lệ."}, 400)

    conn = db.get_db()
    try:
        row = conn.execute(
            "SELECT kind, original_name, stored_name, mime_type, storage_backend FROM files WHERE id = ?",
            (file_id,),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        return json_response({"error": "Không tìm thấy file."}, 404)

    cd = make_content_disposition(disposition, row["original_name"])
    if row["storage_backend"] == "r2":
        if not storage.is_r2_enabled():
            return json_response(
                {"error": "Kho lưu trữ Cloudflare R2 chưa được cấu hình."}, 503
            )
        url = storage.generate_presigned_get_url(
            row["kind"],
            row["stored_name"],
            cd,
            row["mime_type"],
        )
        return web.HTTPFound(
            location=url,
            headers={"Cache-Control": "private, max-age=300"},
        )

    file_path = db.get_file_path(row["kind"], row["stored_name"])
    if not file_path.exists():
        return json_response({"error": "File vật lý không tồn tại trên máy chủ."}, 404)

    headers = {
        "Content-Type": row["mime_type"],
        "Content-Disposition": cd,
        "X-Content-Type-Options": "nosniff",
    }
    if disposition == "inline":
        headers["X-Frame-Options"] = "SAMEORIGIN"

    return web.FileResponse(path=file_path, headers=headers)


async def handle_view_file(request: web.Request) -> web.StreamResponse:
    return await _serve_file(request, "inline")


async def handle_download_file(request: web.Request) -> web.StreamResponse:
    return await _serve_file(request, "attachment")


async def handle_save_progress(request: web.Request) -> web.Response:
    user = auth.require_user(request)
    try:
        lesson_id = int(request.match_info["id"])
    except ValueError:
        return json_response({"error": "ID bài học không hợp lệ."}, 400)

    data = await _read_json_body(request)
    conn = db.get_db()
    try:
        lesson = conn.execute("SELECT id FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
        if not lesson:
            return json_response({"error": "Không tìm thấy bài học."}, 404)

        current = conn.execute(
            "SELECT completed, notes, last_position_sec FROM student_progress WHERE user_id = ? AND lesson_id = ?",
            (user["id"], lesson_id),
        ).fetchone()

        completed = (
            1
            if bool(data["completed"])
            else 0
            if "completed" in data
            else (current["completed"] if current else 0)
        )
        notes = (
            str(data["notes"])
            if "notes" in data and data["notes"] is not None
            else (current["notes"] if current else "")
        )
        try:
            last_pos = (
                max(0.0, float(data["last_position_sec"]))
                if "last_position_sec" in data
                else (float(current["last_position_sec"]) if current else 0.0)
            )
        except (TypeError, ValueError):
            last_pos = float(current["last_position_sec"]) if current else 0.0

        now = auth.iso_utc()
        conn.execute(
            """
            INSERT INTO student_progress (user_id, lesson_id, completed, notes, last_position_sec, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, lesson_id) DO UPDATE SET
                completed = excluded.completed,
                notes = excluded.notes,
                last_position_sec = excluded.last_position_sec,
                updated_at = excluded.updated_at
            """,
            (user["id"], lesson_id, completed, notes, last_pos, now),
        )
        conn.commit()
    finally:
        conn.close()

    return json_response(
        {
            "progress": {
                "completed": bool(completed),
                "notes": notes,
                "last_position_sec": last_pos,
            }
        }
    )


async def handle_teacher_stats(request: web.Request) -> web.Response:
    user = auth.require_teacher(request)
    conn = db.get_db()
    try:
        lesson_count = conn.execute(
            "SELECT COUNT(*) FROM lessons WHERE teacher_id = ?", (user["id"],)
        ).fetchone()[0]
        student_count = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'student'"
        ).fetchone()[0]
        total_completions = conn.execute(
            """
            SELECT COUNT(*)
            FROM student_progress p
            JOIN lessons l ON l.id = p.lesson_id
            JOIN users u ON u.id = p.user_id
            WHERE l.teacher_id = ? AND p.completed = 1 AND u.role = 'student'
            """,
            (user["id"],),
        ).fetchone()[0]
        per_lesson_rows = conn.execute(
            """
            SELECT l.id, l.title, l.level,
                   COUNT(CASE WHEN p.completed = 1 AND u.role = 'student' THEN 1 END) AS completed_count
            FROM lessons l
            LEFT JOIN student_progress p ON p.lesson_id = l.id
            LEFT JOIN users u ON u.id = p.user_id
            WHERE l.teacher_id = ?
            GROUP BY l.id
            ORDER BY l.created_at DESC
            """,
            (user["id"],),
        ).fetchall()
    finally:
        conn.close()

    return json_response(
        {
            "lesson_count": int(lesson_count),
            "student_count": int(student_count),
            "total_completions": int(total_completions),
            "lessons": [
                {
                    "id": r["id"],
                    "title": r["title"],
                    "level": r["level"],
                    "completed_count": int(r["completed_count"]),
                }
                for r in per_lesson_rows
            ],
        }
    )


def create_app(seed_data: bool = True) -> web.Application:
    db.init_db()
    seed.ensure_env_admin()
    if seed_data:
        seed.seed_demo_data()

    app = web.Application(client_max_size=MAX_UPLOAD_BYTES + 4 * 1024 * 1024)
    app.add_routes(
        [
            web.get("/", handle_index),
            web.get("/api/health", handle_health),
            web.get("/api/config", handle_config),
            web.post("/api/auth/register", handle_register),
            web.post("/api/auth/login", handle_login),
            web.post("/api/auth/logout", handle_logout),
            web.get("/api/auth/me", handle_me),
            web.get("/api/lessons", handle_list_lessons),
            web.get("/api/lessons/{id}", handle_get_lesson),
            web.post("/api/lessons", handle_create_lesson),
            web.put("/api/lessons/{id}", handle_update_lesson),
            web.delete("/api/lessons/{id}", handle_delete_lesson),
            web.get("/api/files/{id}/view", handle_view_file),
            web.get("/api/files/{id}/download", handle_download_file),
            web.post("/api/lessons/{id}/progress", handle_save_progress),
            web.get("/api/teacher/stats", handle_teacher_stats),
        ]
    )
    app.router.add_static("/static", STATIC_DIR, show_index=False)
    return app
