"""Shared SQLite setup and connection helpers for the application."""

import os
import sqlite3
import sys
import time
from datetime import datetime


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


def register_user(username, password, email, phone):
    """Create an account using the application's existing password format."""
    connection = get_connection()
    try:
        cursor = connection.execute("""
            INSERT INTO users (username, password, email, phone)
            VALUES (?, ?, ?, ?)
        """, (username, password, email, phone))
        connection.commit()
        return cursor.lastrowid
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def authenticate_user(username, password):
    """Return a matching account ID and username, or None."""
    connection = get_connection()
    try:
        return connection.execute("""
            SELECT id, username
            FROM users
            WHERE username = ? AND password = ?
        """, (username, password)).fetchone()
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
