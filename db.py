from __future__ import annotations

import os
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
_STORAGE_ENV = os.environ.get("STORAGE_DIR", "").strip()
STORAGE_ROOT = Path(_STORAGE_ENV).resolve() if _STORAGE_ENV else BASE_DIR
DATA_DIR = STORAGE_ROOT / "data"
DB_PATH = DATA_DIR / "app.db"
UPLOADS_DIR = STORAGE_ROOT / "uploads"

KIND_SUBDIRS = {
    "lecture": "lectures",
    "audio": "audio",
    "guide": "guides",
}


def upload_subdir(kind: str) -> Path:
    if kind not in KIND_SUBDIRS:
        raise ValueError(f"Unsupported file kind: {kind}")
    path = UPLOADS_DIR / KIND_SUBDIRS[kind]
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_file_path(kind: str, stored_name: str) -> Path:
    return upload_subdir(kind) / stored_name


def get_db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for kind in KIND_SUBDIRS:
        upload_subdir(kind)

    conn = get_db()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('teacher', 'student')),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK(kind IN ('lecture', 'audio', 'guide')),
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                storage_backend TEXT NOT NULL DEFAULT 'local',
                extracted_text TEXT NOT NULL DEFAULT '',
                extracted_html TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS lessons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                topic TEXT NOT NULL DEFAULT 'Giao tiếp',
                level TEXT NOT NULL DEFAULT 'Lớp 1',
                reading_notes TEXT NOT NULL DEFAULT '',
                lecture_file_id INTEGER,
                audio_file_id INTEGER,
                guide_file_id INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (teacher_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (lecture_file_id) REFERENCES files(id) ON DELETE SET NULL,
                FOREIGN KEY (audio_file_id) REFERENCES files(id) ON DELETE SET NULL,
                FOREIGN KEY (guide_file_id) REFERENCES files(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS student_progress (
                user_id INTEGER NOT NULL,
                lesson_id INTEGER NOT NULL,
                completed INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '',
                last_position_sec REAL NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, lesson_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (lesson_id) REFERENCES lessons(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
            CREATE INDEX IF NOT EXISTS idx_lessons_teacher ON lessons(teacher_id);
            CREATE INDEX IF NOT EXISTS idx_progress_lesson ON student_progress(lesson_id);
            """
        )
        # Idempotent migration for existing databases created before R2 support
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(files)").fetchall()
        }
        if "storage_backend" not in cols:
            conn.execute(
                "ALTER TABLE files ADD COLUMN storage_backend TEXT NOT NULL DEFAULT 'local'"
            )
        # Migrate legacy CEFR levels to Lớp 1 - Lớp 5
        conn.execute("UPDATE lessons SET level = 'Lớp 1' WHERE level = 'A1-A2'")
        conn.execute("UPDATE lessons SET level = 'Lớp 3' WHERE level = 'B1-B2'")
        conn.execute("UPDATE lessons SET level = 'Lớp 5' WHERE level = 'C1'")
        conn.commit()
    finally:
        conn.close()
