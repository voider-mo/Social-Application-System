import sqlite3
import tempfile
import unittest
from pathlib import Path

import database


class DatabaseSecurityAndCustomAppsTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.original_database_path = database.DB_PATH
        database.DB_PATH = str(Path(self.temp_directory.name) / "test_appguard.db")
        database.initialize_database()

    def tearDown(self):
        database.DB_PATH = self.original_database_path
        self.temp_directory.cleanup()

    def create_user(self, username, password="correct horse battery staple"):
        return database.register_user(username, password, f"{username}@example.test", "01000000000")

    def stored_password(self, user_id):
        connection = database.get_connection()
        try:
            return connection.execute(
                "SELECT password FROM users WHERE id = ?", (user_id,)
            ).fetchone()[0]
        finally:
            connection.close()

    def test_registration_hashes_passwords_with_independent_salts(self):
        first_id = self.create_user("first")
        second_id = self.create_user("second")
        first_hash = self.stored_password(first_id)
        second_hash = self.stored_password(second_id)

        self.assertNotEqual(first_hash, "correct horse battery staple")
        self.assertTrue(first_hash.startswith("pbkdf2_sha256$1$600000$"))
        self.assertTrue(database.verify_password(first_hash, "correct horse battery staple"))
        self.assertFalse(database.verify_password(first_hash, "wrong password"))
        self.assertEqual(
            database.authenticate_user("first", "correct horse battery staple"),
            (first_id, "first"),
        )
        self.assertIsNone(database.authenticate_user("first", "wrong password"))
        self.assertNotEqual(first_hash.split("$")[3], second_hash.split("$")[3])

    def test_legacy_login_migrates_only_after_correct_password(self):
        connection = database.get_connection()
        try:
            cursor = connection.execute(
                "INSERT INTO users (username,password,email,phone) VALUES (?,?,?,?)",
                ("legacy", "legacy-secret", "legacy@example.test", "01111111111"),
            )
            legacy_id = cursor.lastrowid
            connection.commit()
        finally:
            connection.close()

        session_id, _started = database.start_usage_session(legacy_id, "GitHub")
        self.assertIsNone(database.authenticate_user("legacy", "incorrect"))
        self.assertEqual(self.stored_password(legacy_id), "legacy-secret")

        self.assertEqual(database.authenticate_user("legacy", "legacy-secret"), (legacy_id, "legacy"))
        upgraded_hash = self.stored_password(legacy_id)
        self.assertNotEqual(upgraded_hash, "legacy-secret")
        self.assertTrue(database.verify_password(upgraded_hash, "legacy-secret"))
        self.assertEqual(database.authenticate_user("legacy", "legacy-secret"), (legacy_id, "legacy"))
        self.assertIsNone(database.authenticate_user("legacy", "incorrect"))

        connection = database.get_connection()
        try:
            session = connection.execute(
                "SELECT id, user_id, app_name, end_time FROM usage_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(session, (session_id, legacy_id, "GitHub", None))

    def test_old_schema_is_extended_without_replacing_accounts(self):
        database.DB_PATH = str(Path(self.temp_directory.name) / "legacy_schema.db")
        connection = sqlite3.connect(database.DB_PATH)
        connection.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, password TEXT)")
        connection.execute("INSERT INTO users VALUES (7, 'legacy-schema', 'old-value')")
        connection.execute("""
            CREATE TABLE usage_sessions (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                app_name TEXT NOT NULL,
                start_time DATETIME NOT NULL,
                end_time DATETIME,
                duration_seconds INTEGER DEFAULT 0
            )
        """)
        connection.commit()
        connection.close()

        database.initialize_database()
        connection = database.get_connection()
        try:
            user = connection.execute(
                "SELECT id, username, password, email, phone FROM users WHERE id=7"
            ).fetchone()
            columns = {row[1] for row in connection.execute("PRAGMA table_info(usage_sessions)")}
            custom_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='custom_apps'"
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(user, (7, "legacy-schema", "old-value", None, None))
        self.assertIn("last_seen", columns)
        self.assertIsNotNone(custom_table)

    def test_custom_apps_are_scoped_and_sessions_survive_delete(self):
        user_a = self.create_user("user-a")
        user_b = self.create_user("user-b")
        app_a = database.add_custom_app(user_a, "Notion", "https://notion.so", None)
        app_b = database.add_custom_app(user_b, "Notion", "https://notion.so", None)
        session_id, _started = database.start_usage_session(user_a, "Notion")

        self.assertEqual(len(database.get_custom_apps(user_a)), 1)
        self.assertEqual(len(database.get_custom_apps(user_b)), 1)
        self.assertIsNone(database.get_custom_app(user_a, app_b))
        self.assertFalse(database.update_custom_app(user_a, app_b, "Changed", "https://changed.test", None))
        self.assertFalse(database.delete_custom_app(user_a, app_b))
        self.assertTrue(database.update_custom_app(user_a, app_a, "Workspace", "https://notion.so/home", None))
        self.assertTrue(database.delete_custom_app(user_a, app_a))
        self.assertEqual(database.get_custom_apps(user_a), [])
        self.assertEqual(len(database.get_custom_apps(user_b)), 1)
        stats, _total_seconds, total_sessions = database.get_usage_stats(user_a)
        self.assertEqual(stats[0][0], "Notion")
        self.assertEqual(total_sessions, 1)

        connection = database.get_connection()
        try:
            session = connection.execute(
                "SELECT user_id, app_name FROM usage_sessions WHERE id = ?", (session_id,)
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(session, (user_a, "Notion"))

    def test_urls_are_validated_and_duplicates_are_user_local(self):
        user_a = self.create_user("url-a")
        user_b = self.create_user("url-b")
        with self.assertRaises(ValueError):
            database.add_custom_app(user_a, "Invalid", "javascript:alert(1)")
        database.add_custom_app(user_a, "One", "https://example.test")
        with self.assertRaises(sqlite3.IntegrityError):
            database.add_custom_app(user_a, "Duplicate", "https://EXAMPLE.test/")
        self.assertGreater(database.add_custom_app(user_b, "Same URL", "https://example.test"), 0)


if __name__ == "__main__":
    unittest.main()
