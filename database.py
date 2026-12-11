"""Shared SQLite setup and connection helpers for the application."""

import base64
import hashlib
import hmac
import os
import secrets
import sqlite3
import sys
import time
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit


PASSWORD_ALGORITHM = "pbkdf2_sha256"
PASSWORD_VERSION = "1"
PASSWORD_ITERATIONS = 600_000
PASSWORD_SALT_BYTES = 16
PASSWORD_MAX_BYTES = 1024
PASSWORD_MAX_ITERATIONS = 2_000_000


def get_database_path():
    if getattr(sys, "frozen", False):
        app_directory = os.path.dirname(sys.executable)
    else:
        app_directory = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(app_directory, "appguard.db")


DB_PATH = get_database_path()


def get_connection():
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.execute("PRAGMA busy_timeout = 15000")
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database():
    """Create the current schema and safely migrate older user records."""
    connection = get_connection()
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                email TEXT UNIQUE,
                phone TEXT
            )
        """)

        user_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(users)")
        }
        if "email" not in user_columns:
            connection.execute("ALTER TABLE users ADD COLUMN email TEXT")
        if "phone" not in user_columns:
            connection.execute("ALTER TABLE users ADD COLUMN phone TEXT")

        legacy_table_exists = connection.execute("""
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'user_details'
        """).fetchone()
        if legacy_table_exists:
            connection.execute("""
                UPDATE users
                SET email = COALESCE(email, (
                        SELECT email FROM user_details
                        WHERE user_id = users.id
                    )),
                    phone = COALESCE(phone, (
                        SELECT phone FROM user_details
                        WHERE user_id = users.id
                    ))
                WHERE EXISTS (
                    SELECT 1 FROM user_details WHERE user_id = users.id
                )
            """)

        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email)"
        )
        connection.execute("""
            CREATE TABLE IF NOT EXISTS usage_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                app_name TEXT NOT NULL,
                start_time DATETIME NOT NULL,
                last_seen DATETIME,
                end_time DATETIME,
                duration_seconds INTEGER DEFAULT 0,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS custom_apps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                app_name TEXT NOT NULL,
                app_url TEXT NOT NULL,
                icon_path TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_custom_apps_user_url
            ON custom_apps(user_id, app_url COLLATE NOCASE)
        """)
        session_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(usage_sessions)")
        }
        if "last_seen" not in session_columns:
            connection.execute("ALTER TABLE usage_sessions ADD COLUMN last_seen DATETIME")
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _derive_password_hash(password, salt, iterations):
    if not isinstance(password, str):
        raise ValueError("Password must be text")
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > PASSWORD_MAX_BYTES:
        raise ValueError("Password is too long")
    return hashlib.pbkdf2_hmac("sha256", password_bytes, salt, iterations)


def hash_password(password):
    """Return a versioned PBKDF2 hash with a fresh random salt."""
    salt = secrets.token_bytes(PASSWORD_SALT_BYTES)
    digest = _derive_password_hash(password, salt, PASSWORD_ITERATIONS)
    salt_text = base64.urlsafe_b64encode(salt).decode("ascii").rstrip("=")
    digest_text = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return f"{PASSWORD_ALGORITHM}${PASSWORD_VERSION}${PASSWORD_ITERATIONS}${salt_text}${digest_text}"


def _has_password_hash_marker(stored_password):
    return stored_password.split("$", 1)[0] == PASSWORD_ALGORITHM


def verify_password(stored_password, password):
    """Verify the supported encoded password format without logging secrets."""
    if not isinstance(stored_password, str) or not isinstance(password, str):
        return False
    try:
        algorithm, version, iteration_text, salt_text, digest_text = stored_password.split("$")
        if algorithm != PASSWORD_ALGORITHM or version != PASSWORD_VERSION:
            return False
        iterations = int(iteration_text)
        if not 100_000 <= iterations <= PASSWORD_MAX_ITERATIONS:
            return False
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        expected = base64.urlsafe_b64decode(digest_text + "=" * (-len(digest_text) % 4))
        if len(salt) != PASSWORD_SALT_BYTES or len(expected) != hashlib.sha256().digest_size:
            return False
        actual = _derive_password_hash(password, salt, iterations)
    except (ValueError, TypeError, UnicodeError):
        return False
    return hmac.compare_digest(actual, expected)


def register_user(username, password, email, phone):
    """Create an account while storing only its password hash."""
    password_hash = hash_password(password)
    connection = get_connection()
    try:
        cursor = connection.execute("""
            INSERT INTO users (username, password, email, phone)
            VALUES (?, ?, ?, ?)
        """, (username, password_hash, email, phone))
        connection.commit()
        return cursor.lastrowid
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def authenticate_user(username, password):
    """Verify an account and upgrade a valid legacy password in place."""
    if not isinstance(password, str) or len(password.encode("utf-8")) > PASSWORD_MAX_BYTES:
        return None
    connection = get_connection()
    try:
        row = connection.execute("""
            SELECT id, username, password
            FROM users
            WHERE username = ?
        """, (username,)).fetchone()
        if row is None:
            return None

        user_id, stored_username, stored_password = row
        if _has_password_hash_marker(stored_password):
            return (user_id, stored_username) if verify_password(stored_password, password) else None

        try:
            matches_legacy = hmac.compare_digest(
                stored_password.encode("utf-8"), password.encode("utf-8")
            )
        except (AttributeError, UnicodeError):
            return None
        if not matches_legacy:
            return None

        replacement_hash = hash_password(password)
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            "SELECT password FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if current is None:
            connection.rollback()
            return None
        current_password = current[0]
        if _has_password_hash_marker(current_password):
            connection.commit()
            return (user_id, stored_username) if verify_password(current_password, password) else None
        try:
            still_matches = hmac.compare_digest(
                current_password.encode("utf-8"), password.encode("utf-8")
            )
        except (AttributeError, UnicodeError):
            connection.rollback()
            return None
        if not still_matches:
            connection.rollback()
            return None

        connection.execute(
            "UPDATE users SET password = ? WHERE id = ?",
            (replacement_hash, user_id),
        )
        connection.commit()
        return user_id, stored_username
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def normalize_custom_app_url(app_url):
    """Validate and normalize a custom app's HTTP or HTTPS URL."""
    value = (app_url or "").strip()
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError
        if parsed.username is not None or parsed.password is not None:
            raise ValueError
        parsed.port
    except ValueError as exc:
        raise ValueError("Enter a valid website URL starting with http:// or https://") from exc
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or "/", parsed.query, parsed.fragment))


def get_custom_apps(user_id):
    """List only the custom apps belonging to one account."""
    if user_id is None:
        return []
    connection = get_connection()
    try:
        return connection.execute("""
            SELECT id, app_name, app_url, icon_path, created_at
            FROM custom_apps
            WHERE user_id = ?
            ORDER BY id
        """, (user_id,)).fetchall()
    finally:
        connection.close()


def get_custom_app(user_id, app_id):
    """Fetch one custom app only when it belongs to the signed-in account."""
    if user_id is None:
        return None
    connection = get_connection()
    try:
        return connection.execute("""
            SELECT id, app_name, app_url, icon_path, created_at
            FROM custom_apps
            WHERE user_id = ? AND id = ?
        """, (user_id, app_id)).fetchone()
    finally:
        connection.close()


def add_custom_app(user_id, app_name, app_url, icon_path=None):
    """Add an app for one user; the same URL cannot be duplicated for that user."""
    if user_id is None:
        raise ValueError("A signed-in user is required")
    name = (app_name or "").strip()
    if not name:
        raise ValueError("App name cannot be empty")
    url = normalize_custom_app_url(app_url)
    connection = get_connection()
    try:
        cursor = connection.execute("""
            INSERT INTO custom_apps (user_id, app_name, app_url, icon_path)
            VALUES (?, ?, ?, ?)
        """, (user_id, name, url, icon_path))
        connection.commit()
        return cursor.lastrowid
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_custom_app(user_id, app_id, app_name, app_url, icon_path):
    """Update only a custom app owned by the signed-in user."""
    if user_id is None:
        return False
    name = (app_name or "").strip()
    if not name:
        raise ValueError("App name cannot be empty")
    url = normalize_custom_app_url(app_url)
    connection = get_connection()
    try:
        cursor = connection.execute("""
            UPDATE custom_apps
            SET app_name = ?, app_url = ?, icon_path = ?
            WHERE user_id = ? AND id = ?
        """, (name, url, icon_path, user_id, app_id))
        connection.commit()
        return cursor.rowcount == 1
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def delete_custom_app(user_id, app_id):
    """Delete only an app owned by the signed-in user."""
    if user_id is None:
        return False
    connection = get_connection()
    try:
        cursor = connection.execute(
            "DELETE FROM custom_apps WHERE user_id = ? AND id = ?",
            (user_id, app_id),
        )
        connection.commit()
        return cursor.rowcount == 1
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def custom_icon_is_used(icon_path):
    if not icon_path:
        return False
    connection = get_connection()
    try:
        return connection.execute(
            "SELECT 1 FROM custom_apps WHERE icon_path = ? LIMIT 1",
            (icon_path,),
        ).fetchone() is not None
    finally:
        connection.close()


def start_usage_session(user_id, app_name):
    """Create one usage record and return its ID and monotonic start time."""
    connection = get_connection()
    try:
        start_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor = connection.execute("""
            INSERT INTO usage_sessions (user_id, app_name, start_time, last_seen)
            VALUES (?, ?, ?, ?)
        """, (user_id, app_name, start_time, start_time))
        connection.commit()
        return cursor.lastrowid, time.monotonic()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def end_usage_session(session_id, start_timestamp):
    """Save the final end time and measured duration for a usage record."""
    if session_id is None:
        return

    duration = max(0, int(time.monotonic() - start_timestamp))
    end_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    connection = get_connection()
    try:
        connection.execute("""
            UPDATE usage_sessions
            SET end_time = ?, last_seen = ?, duration_seconds = ?
            WHERE id = ? AND end_time IS NULL
        """, (end_time, end_time, duration, session_id))
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_usage_stats(user_id):
    """Return per-app totals and overall usage counts for one account."""
    if user_id is None:
        return [], 0, 0

    connection = get_connection()
    try:
        records = connection.execute("""
            SELECT app_name, start_time, end_time, duration_seconds
            FROM usage_sessions
            WHERE user_id = ?
        """, (user_id,)).fetchall()
    finally:
        connection.close()

    totals = {}
    counts = {}
    now = datetime.now()
    for app_name, start_time, end_time, duration in records:
        seconds = int(duration or 0)
        if end_time is None and start_time:
            try:
                started = datetime.strptime(start_time, "%Y-%m-%d %H:%M:%S")
                seconds = max(seconds, int((now - started).total_seconds()))
            except ValueError:
                pass
        totals[app_name] = totals.get(app_name, 0) + seconds
        counts[app_name] = counts.get(app_name, 0) + 1

    rows = sorted(
        [(name, seconds, counts[name]) for name, seconds in totals.items()],
        key=lambda row: row[1],
        reverse=True,
    )
    return rows, sum(totals.values()), sum(counts.values())


def recover_open_usage_sessions():
    """Close sessions left open by a previous application shutdown."""
    connection = get_connection()
    try:
        now = connection.execute(
            "SELECT strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')"
        ).fetchone()[0]
        cursor = connection.execute("""
            UPDATE usage_sessions
            SET end_time = COALESCE(last_seen, ?),
                duration_seconds = MAX(
                    COALESCE(duration_seconds, 0),
                    MAX(0, CAST(
                        (julianday(COALESCE(last_seen, ?)) - julianday(start_time)) * 86400 AS INTEGER
                    ))
                )
            WHERE end_time IS NULL
        """, (now, now))
        connection.commit()
        return cursor.rowcount
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_usage_heartbeat(session_id, start_timestamp):
    """Persist recent usage so crash recovery does not count downtime."""
    connection = get_connection()
    try:
        now = connection.execute(
            "SELECT strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')"
        ).fetchone()[0]
        duration = max(0, int(time.monotonic() - start_timestamp))
        connection.execute("""
            UPDATE usage_sessions
            SET last_seen = ?, duration_seconds = MAX(COALESCE(duration_seconds, 0), ?)
            WHERE id = ? AND end_time IS NULL
        """, (now, duration, session_id))
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()
