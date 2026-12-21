"""Repository for generation_jobs table."""

from __future__ import annotations

import sqlite3
from typing import Any

from dreamina_controller.core.database import Database, utc_now_iso
from dreamina_controller.models.generation_job import (
    GenerationJob,
    GenerationSettings,
    JobStatus,
)


_UNSET: Any = object()


def _row_to_job(row: sqlite3.Row) -> GenerationJob:
    return GenerationJob(
        id=int(row["id"]),
        project_id=int(row["project_id"]),
        scene_number=int(row["scene_number"]),
        prompt=str(row["prompt"]),
        model=str(row["model"]),
        settings_json=str(row["settings_json"]),
        task_id=row["task_id"],
        dreamina_node_id=row["dreamina_node_id"],
        resource_id=row["resource_id"],
        status=JobStatus(str(row["status"])),
        retry_count=int(row["retry_count"]),
        error_message=row["error_message"],
        submitted_at=row["submitted_at"],
        completed_at=row["completed_at"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


class JobRepository:
    """Persistent storage operations for generation jobs."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def create(
        self,
        project_id: int,
        scene_number: int,
        prompt: str,
        model: str,
        *,
        settings: GenerationSettings | str | None = None,
        status: JobStatus = JobStatus.PENDING,
    ) -> GenerationJob:
        now = utc_now_iso()
        settings_json = (
            settings.to_json()
            if isinstance(settings, GenerationSettings)
            else (settings or GenerationSettings().to_json())
        )
        with self._db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO generation_jobs (
                    project_id, scene_number, prompt, model, settings_json,
                    status, retry_count, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (project_id, scene_number, prompt, model, settings_json, status.value, now, now),
            )
            job_id = int(cur.lastrowid)
        job = self.get_by_id(job_id)
        assert job is not None
        return job

    def create_batch(
        self,
        project_id: int,
        items: list[tuple[int, str, str, GenerationSettings | str | None]],
    ) -> list[GenerationJob]:
        """Atomically insert multiple scene jobs inside a single transaction."""
        now = utc_now_iso()
        inserted_ids: list[int] = []
        with self._db.transaction() as conn:
            for scene_number, prompt, model, settings in items:
                settings_json = (
                    settings.to_json()
                    if isinstance(settings, GenerationSettings)
                    else (settings or GenerationSettings().to_json())
                )
                cur = conn.execute(
                    """
                    INSERT INTO generation_jobs (
                        project_id, scene_number, prompt, model, settings_json,
                        status, retry_count, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        project_id,
                        scene_number,
                        prompt,
                        model,
                        settings_json,
                        JobStatus.PENDING.value,
                        now,
                        now,
                    ),
                )
                inserted_ids.append(int(cur.lastrowid))
        if not inserted_ids:
            return []
        placeholders = ",".join("?" for _ in inserted_ids)
        rows = self._db.fetchall(
            f"SELECT * FROM generation_jobs WHERE id IN ({placeholders}) ORDER BY scene_number ASC",
            inserted_ids,
        )
        return [_row_to_job(r) for r in rows]

    def get_by_id(self, job_id: int) -> GenerationJob | None:
        row = self._db.fetchone("SELECT * FROM generation_jobs WHERE id = ?", (job_id,))
        return _row_to_job(row) if row is not None else None

    def get_by_task_id(self, task_id: str) -> GenerationJob | None:
        row = self._db.fetchone("SELECT * FROM generation_jobs WHERE task_id = ?", (task_id,))
        return _row_to_job(row) if row is not None else None

    def list_by_project(
        self,
        project_id: int,
        *,
        status: JobStatus | None = None,
    ) -> list[GenerationJob]:
        if status is None:
            rows = self._db.fetchall(
                "SELECT * FROM generation_jobs WHERE project_id = ? ORDER BY scene_number ASC",
                (project_id,),
            )
        else:
            rows = self._db.fetchall(
                """
                SELECT * FROM generation_jobs
                WHERE project_id = ? AND status = ?
                ORDER BY scene_number ASC
                """,
                (project_id, status.value),
            )
        return [_row_to_job(r) for r in rows]

    def list_incomplete(self, project_id: int | None = None) -> list[GenerationJob]:
        """Return jobs that are not in terminal states (VERIFIED, FAILED, CANCELLED)."""
        terminal = (
            JobStatus.VERIFIED.value,
            JobStatus.FAILED.value,
            JobStatus.CANCELLED.value,
        )
        if project_id is None:
            rows = self._db.fetchall(
                """
                SELECT * FROM generation_jobs
                WHERE status NOT IN (?, ?, ?)
                ORDER BY project_id ASC, scene_number ASC
                """,
                terminal,
            )
        else:
            rows = self._db.fetchall(
                """
                SELECT * FROM generation_jobs
                WHERE project_id = ? AND status NOT IN (?, ?, ?)
                ORDER BY scene_number ASC
                """,
                (project_id, *terminal),
            )
        return [_row_to_job(r) for r in rows]

    def update_prompt_and_settings(
        self,
        job_id: int,
        *,
        prompt: str | None = None,
        model: str | None = None,
        settings: GenerationSettings | str | None = None,
    ) -> GenerationJob | None:
        now = utc_now_iso()
        updates: list[str] = ["updated_at = ?"]
        params: list[Any] = [now]
        if prompt is not None:
            updates.append("prompt = ?")
            params.append(prompt)
        if model is not None:
            updates.append("model = ?")
            params.append(model)
        if settings is not None:
            settings_json = (
                settings.to_json() if isinstance(settings, GenerationSettings) else settings
            )
            updates.append("settings_json = ?")
            params.append(settings_json)
        params.append(job_id)
        with self._db.transaction() as conn:
            conn.execute(
                f"UPDATE generation_jobs SET {', '.join(updates)} WHERE id = ?",
                params,
            )
        return self.get_by_id(job_id)

    def update_state(
        self,
        job_id: int,
        new_status: JobStatus,
        *,
        task_id: str | None = _UNSET,
        dreamina_node_id: str | None = _UNSET,
        resource_id: str | None = _UNSET,
        error_message: str | None = _UNSET,
        retry_count: int = _UNSET,
        submitted_at: str | None = _UNSET,
        completed_at: str | None = _UNSET,
    ) -> GenerationJob | None:
        """Atomically update job status and any explicitly provided fields."""
        now = utc_now_iso()
        clauses = ["status = ?", "updated_at = ?"]
        params: list[Any] = [new_status.value, now]

        optional_fields = (
            ("task_id", task_id),
            ("dreamina_node_id", dreamina_node_id),
            ("resource_id", resource_id),
            ("error_message", error_message),
            ("retry_count", retry_count),
            ("submitted_at", submitted_at),
            ("completed_at", completed_at),
        )
        for col, val in optional_fields:
            if val is not _UNSET:
                clauses.append(f"{col} = ?")
                params.append(val)

        params.append(job_id)
        with self._db.transaction() as conn:
            conn.execute(
                f"UPDATE generation_jobs SET {', '.join(clauses)} WHERE id = ?",
                params,
            )
        return self.get_by_id(job_id)

    def delete(self, job_id: int) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM generation_jobs WHERE id = ?", (job_id,))
            return cur.rowcount > 0
