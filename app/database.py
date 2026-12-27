import hashlib
import json
import sqlite3
from datetime import datetime

DB_PATH = "outreach_history.db"


def get_user_hash(user_email: str) -> str:
    return hashlib.sha256(user_email.strip().lower().encode("utf-8")).hexdigest()[:12]


def get_user_table_name(user_email: str) -> str:
    return f"campaigns_{get_user_hash(user_email)}"


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                user_email TEXT PRIMARY KEY,
                user_hash TEXT NOT NULL,
                display_name TEXT,
                preferred_workspace TEXT,
                voice_tone TEXT,
                resume_path TEXT,
                portfolio_csv_path TEXT,
                created_at TEXT,
                last_login TEXT
            )"""
        )


def ensure_user_workspace(user_email: str, preferred_workspace: str = "b2b") -> dict:
    init_db()
    normalized_email = user_email.strip().lower()
    user_hash = get_user_hash(normalized_email)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    default_display_name = normalized_email.split("@", 1)[0].title()
    table_name = get_user_table_name(normalized_email)

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """INSERT INTO users (
                user_email, user_hash, display_name, preferred_workspace, voice_tone,
                resume_path, portfolio_csv_path, created_at, last_login
            ) VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, ?)
            ON CONFLICT(user_email) DO UPDATE SET last_login = excluded.last_login""",
            (normalized_email, user_hash, default_display_name, preferred_workspace, None, now, now),
        )
        conn.execute(
            f"""CREATE TABLE IF NOT EXISTS {table_name} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT,
                role TEXT,
                mode TEXT,
                tone TEXT,
                engine TEXT,
                skills TEXT,
                matched_projects TEXT,
                similarity_score REAL,
                quality_score INTEGER,
                critique_notes TEXT,
                email_draft TEXT,
                followup_draft TEXT,
                status TEXT DEFAULT 'Drafted'
            )"""
        )
        profile = conn.execute(
            "SELECT * FROM users WHERE user_email = ?", (normalized_email,)
        ).fetchone()
        return dict(profile)


def update_user_profile(
    user_email: str,
    display_name: str = None,
    preferred_workspace: str = None,
    voice_tone: str = None,
    resume_path: str = None,
    portfolio_csv_path: str = None,
):
    init_db()
    normalized_email = user_email.strip().lower()
    with sqlite3.connect(DB_PATH) as conn:
        exists = conn.execute(
            "SELECT 1 FROM users WHERE user_email = ?", (normalized_email,)
        ).fetchone()
    if not exists:
        ensure_user_workspace(normalized_email)
    changes = {
        "display_name": display_name,
        "preferred_workspace": preferred_workspace,
        "voice_tone": voice_tone,
        "resume_path": resume_path,
        "portfolio_csv_path": portfolio_csv_path,
    }
    assignments = [f"{column} = ?" for column, value in changes.items() if value is not None]
    values = [value for value in changes.values() if value is not None]
    if not assignments:
        return
    values.append(normalized_email)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            f"UPDATE users SET {', '.join(assignments)} WHERE user_email = ?", values
        )


def save_campaign(
    user_email: str,
    role,
    mode,
    tone,
    engine,
    skills,
    matched_projects,
    similarity_score,
    quality_score,
    critique_notes,
    email_draft,
    followup_draft="",
):
    ensure_user_workspace(user_email)
    table_name = get_user_table_name(user_email)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            f"""INSERT INTO {table_name} (
                timestamp, role, mode, tone, engine, skills, matched_projects,
                similarity_score, quality_score, critique_notes, email_draft, followup_draft, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Drafted')""",
            (
                datetime.now().strftime("%Y-%m-%d %H:%M"), role, mode, tone, engine,
                json.dumps(skills), json.dumps(matched_projects), round(similarity_score, 1),
                quality_score, critique_notes, email_draft, followup_draft,
            ),
        )


def fetch_all_campaigns(user_email: str) -> list:
    ensure_user_workspace(user_email)
    table_name = get_user_table_name(user_email)
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(f"SELECT * FROM {table_name} ORDER BY id DESC").fetchall()
        return [dict(row) for row in rows]


def update_campaign_status(user_email: str, campaign_id: int, new_status: str):
    ensure_user_workspace(user_email)
    table_name = get_user_table_name(user_email)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            f"UPDATE {table_name} SET status = ? WHERE id = ?", (new_status, campaign_id)
        )
