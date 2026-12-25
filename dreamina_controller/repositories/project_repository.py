"""Repository for projects table."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from dreamina_controller.core.database import Database, utc_now_iso
from dreamina_controller.models.generation_job import JobStatus
from dreamina_controller.models.project import Project, ProjectStats


def _row_to_project(row: sqlite3.Row) -> Project:
    keys = row.keys()
    media_type = str(row["media_type"]) if "media_type" in keys and row["media_type"] else "video"
    return Project(
        id=int(row["id"]),
        name=str(row["name"]),
        output_dir=str(row["output_dir"]),
        dreamina_project_id=row["dreamina_project_id"],
        dreamina_web_url=row["dreamina_web_url"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        media_type=media_type,
    )


class ProjectRepository:
    """CRUD and statistics queries for projects."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def create(
        self,
        name: str,
        output_dir: str | Path,
        *,
        dreamina_project_id: str | None = None,
        dreamina_web_url: str | None = None,
        media_type: str = "video",
    ) -> Project:
        now = utc_now_iso()
        normalized_type = media_type if media_type in ("video", "image") else "video"
        with self._db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO projects (
                    name, output_dir, dreamina_project_id, dreamina_web_url, media_type, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name.strip(),
                    str(output_dir),
                    dreamina_project_id,
                    dreamina_web_url,
                    normalized_type,
                    now,
                    now,
                ),
            )
            project_id = int(cur.lastrowid)
        project = self.get_by_id(project_id)
        assert project is not None
        return project

    def get_by_id(self, project_id: int) -> Project | None:
        row = self._db.fetchone("SELECT * FROM projects WHERE id = ?", (project_id,))
        return _row_to_project(row) if row is not None else None

    def list_all(self, *, media_type: str | None = None) -> list[Project]:
        if media_type is None:
            rows = self._db.fetchall("SELECT * FROM projects ORDER BY updated_at DESC, id DESC")
        else:
            rows = self._db.fetchall(
                "SELECT * FROM projects WHERE media_type = ? ORDER BY updated_at DESC, id DESC",
                (media_type,),
            )
        return [_row_to_project(r) for r in rows]

    def rename(self, project_id: int, new_name: str) -> Project | None:
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE projects SET name = ?, updated_at = ? WHERE id = ?",
                (new_name.strip(), now, project_id),
            )
        return self.get_by_id(project_id)

    def update_output_dir(self, project_id: int, output_dir: str | Path) -> Project | None:
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE projects SET output_dir = ?, updated_at = ? WHERE id = ?",
                (str(output_dir), now, project_id),
            )
        return self.get_by_id(project_id)

    def bind_dreamina_canvas(
        self,
        project_id: int,
        dreamina_project_id: str,
        dreamina_web_url: str | None = None,
    ) -> Project | None:
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE projects
                SET dreamina_project_id = ?, dreamina_web_url = ?, updated_at = ?
                WHERE id = ?
                """,
                (dreamina_project_id, dreamina_web_url, now, project_id),
            )
        return self.get_by_id(project_id)

    def delete(self, project_id: int) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            return cur.rowcount > 0

    def get_stats(self, project_id: int | None = None) -> ProjectStats:
        """Return aggregated job counts for a single project or across all projects."""
        if project_id is None:
            rows = self._db.fetchall(
                "SELECT status, COUNT(*) AS cnt FROM generation_jobs GROUP BY status"
            )
        else:
            rows = self._db.fetchall(
                "SELECT status, COUNT(*) AS cnt FROM generation_jobs WHERE project_id = ? GROUP BY status",
                (project_id,),
            )

        counts = {str(row["status"]): int(row["cnt"]) for row in rows}
        total = sum(counts.values())
        return ProjectStats(
            total=total,
            pending=counts.get(JobStatus.PENDING.value, 0),
            submitting=counts.get(JobStatus.SUBMITTING.value, 0),
            processing=counts.get(JobStatus.PROCESSING.value, 0),
            completed=counts.get(JobStatus.COMPLETED.value, 0),
            downloading=counts.get(JobStatus.DOWNLOADING.value, 0),
            verified=counts.get(JobStatus.VERIFIED.value, 0),
            failed=counts.get(JobStatus.FAILED.value, 0),
            retry_wait=counts.get(JobStatus.RETRY_WAIT.value, 0),
            unknown=counts.get(JobStatus.UNKNOWN.value, 0),
            cancelled=counts.get(JobStatus.CANCELLED.value, 0),
        )
