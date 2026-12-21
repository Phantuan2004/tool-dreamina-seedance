"""Repository for assets table."""

from __future__ import annotations

import sqlite3

from dreamina_controller.core.database import Database, utc_now_iso
from dreamina_controller.models.asset import Asset


def _row_to_asset(row: sqlite3.Row) -> Asset:
    return Asset(
        id=int(row["id"]),
        job_id=int(row["job_id"]),
        file_path=str(row["file_path"]),
        file_size=int(row["file_size"]),
        duration=float(row["duration"]) if row["duration"] is not None else None,
        sha256=row["sha256"],
        width=int(row["width"]) if row["width"] is not None else None,
        height=int(row["height"]) if row["height"] is not None else None,
        format_name=row["format_name"],
        verified=bool(row["verified"]),
        created_at=str(row["created_at"]),
    )


class AssetRepository:
    """Persistent storage operations for downloaded media assets."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def upsert(
        self,
        job_id: int,
        file_path: str,
        *,
        file_size: int = 0,
        duration: float | None = None,
        sha256: str | None = None,
        width: int | None = None,
        height: int | None = None,
        format_name: str | None = None,
        verified: bool = False,
    ) -> Asset:
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO assets (
                    job_id, file_path, file_size, duration, sha256,
                    width, height, format_name, verified, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    file_path = excluded.file_path,
                    file_size = excluded.file_size,
                    duration = excluded.duration,
                    sha256 = excluded.sha256,
                    width = excluded.width,
                    height = excluded.height,
                    format_name = excluded.format_name,
                    verified = excluded.verified
                """,
                (
                    job_id,
                    file_path,
                    file_size,
                    duration,
                    sha256,
                    width,
                    height,
                    format_name,
                    1 if verified else 0,
                    now,
                ),
            )
        asset = self.get_by_job_id(job_id)
        assert asset is not None
        return asset

    def get_by_job_id(self, job_id: int) -> Asset | None:
        row = self._db.fetchone("SELECT * FROM assets WHERE job_id = ?", (job_id,))
        return _row_to_asset(row) if row is not None else None

    def list_by_project(self, project_id: int) -> list[Asset]:
        rows = self._db.fetchall(
            """
            SELECT a.*
            FROM assets a
            INNER JOIN generation_jobs j ON j.id = a.job_id
            WHERE j.project_id = ?
            ORDER BY j.scene_number ASC
            """,
            (project_id,),
        )
        return [_row_to_asset(r) for r in rows]

    def count_verified(self, project_id: int | None = None) -> int:
        if project_id is None:
            row = self._db.fetchone("SELECT COUNT(*) AS cnt FROM assets WHERE verified = 1")
        else:
            row = self._db.fetchone(
                """
                SELECT COUNT(*) AS cnt
                FROM assets a
                INNER JOIN generation_jobs j ON j.id = a.job_id
                WHERE j.project_id = ? AND a.verified = 1
                """,
                (project_id,),
            )
        return int(row["cnt"]) if row is not None else 0
