"""Repository for app_settings key-value table."""

from __future__ import annotations

from dreamina_controller.core.database import Database, utc_now_iso


class SettingsRepository:
    """Persistent application settings backed by SQLite app_settings table."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def get(self, key: str, default: str | None = None) -> str | None:
        row = self._db.fetchone("SELECT value FROM app_settings WHERE key = ?", (key,))
        return str(row["value"]) if row is not None else default

    def set(self, key: str, value: str) -> None:
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, str(value), now),
            )

    def get_all(self) -> dict[str, str]:
        rows = self._db.fetchall("SELECT key, value FROM app_settings ORDER BY key ASC")
        return {str(row["key"]): str(row["value"]) for row in rows}

    def delete(self, key: str) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM app_settings WHERE key = ?", (key,))
            return cur.rowcount > 0
