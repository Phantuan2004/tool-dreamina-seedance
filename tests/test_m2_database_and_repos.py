"""Milestone 2 unit tests for SQLite database, migrations, and repositories."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from dreamina_controller.core.database import Database
from dreamina_controller.core.events import EventBus
from dreamina_controller.models import GenerationSettings, JobStatus
from dreamina_controller.repositories import (
    AssetRepository,
    JobRepository,
    ProjectRepository,
    SettingsRepository,
)


class TestDatabaseAndRepositories(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test.db"
        self.db = Database(self.db_path)
        applied = self.db.migrate()
        self.assertEqual(applied, [1, 2])
        self.projects = ProjectRepository(self.db)
        self.jobs = JobRepository(self.db)
        self.assets = AssetRepository(self.db)
        self.settings = SettingsRepository(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp_dir.cleanup()

    def test_migrate_is_idempotent(self) -> None:
        second = self.db.migrate()
        self.assertEqual(second, [])

    def test_project_crud_and_canvas_binding(self) -> None:
        proj = self.projects.create("Monkey Short", "C:/Videos/Monkey")
        self.assertGreater(proj.id, 0)
        self.assertEqual(proj.name, "Monkey Short")

        renamed = self.projects.rename(proj.id, "Monkey Ep 1")
        assert renamed is not None
        self.assertEqual(renamed.name, "Monkey Ep 1")

        bound = self.projects.bind_dreamina_canvas(
            proj.id,
            "11111111-1111-1111-1111-111111111111",
            "https://dreamina.capcut.com/ai-tool/ai-canvas/11111111-1111-1111-1111-111111111111",
        )
        assert bound is not None
        self.assertEqual(bound.dreamina_project_id, "11111111-1111-1111-1111-111111111111")
        self.assertEqual(len(self.projects.list_all()), 1)

        self.assertTrue(self.projects.delete(proj.id))
        self.assertIsNone(self.projects.get_by_id(proj.id))

    def test_job_batch_transaction_and_state_updates(self) -> None:
        proj = self.projects.create("Batch Test", "C:/Videos/Batch")
        s1 = GenerationSettings(mode="t2v", ratio="16:9", resolution="480p", duration=4)
        created = self.jobs.create_batch(
            proj.id,
            [
                (2, "Scene two prompt", "seedance_2.0_fast", s1),
                (1, "Scene one prompt", "seedance_2.0_fast", s1),
            ],
        )
        # Returned ordered by scene_number ASC
        self.assertEqual([j.scene_number for j in created], [1, 2])
        self.assertEqual(created[0].scene_filename, "scene_001.mp4")

        # Duplicate scene_number rolls back entire batch transaction
        with self.assertRaises(sqlite3.IntegrityError):
            self.jobs.create_batch(
                proj.id,
                [
                    (3, "Scene three", "seedance_2.0_fast", s1),
                    (2, "Duplicate two", "seedance_2.0_fast", s1),
                ],
            )
        self.assertEqual(len(self.jobs.list_by_project(proj.id)), 2)

        job1 = created[0]
        updated = self.jobs.update_state(
            job1.id,
            JobStatus.PROCESSING,
            task_id="sub-uuid-1",
            dreamina_node_id="node_xyz",
            submitted_at="2026-12-17T01:00:00+00:00",
        )
        assert updated is not None
        self.assertEqual(updated.status, JobStatus.PROCESSING)
        self.assertEqual(updated.task_id, "sub-uuid-1")
        self.assertEqual(self.jobs.get_by_task_id("sub-uuid-1").id, job1.id)  # type: ignore[union-attr]

        # Partial state update preserves existing task_id/dreamina_node_id
        completed = self.jobs.update_state(
            job1.id,
            JobStatus.COMPLETED,
            resource_id="res-uuid-1",
            completed_at="2026-12-17T01:02:00+00:00",
        )
        assert completed is not None
        self.assertEqual(completed.task_id, "sub-uuid-1")
        self.assertEqual(completed.resource_id, "res-uuid-1")

        stats = self.projects.get_stats(proj.id)
        self.assertEqual(stats.total, 2)
        self.assertEqual(stats.completed, 1)
        self.assertEqual(stats.pending, 1)

    def test_assets_settings_and_event_bus(self) -> None:
        proj = self.projects.create("Assets Test", "C:/Videos/Assets")
        job = self.jobs.create(proj.id, 1, "Prompt", "seedance_2.0_fast")

        asset = self.assets.upsert(job.id, "C:/Videos/Assets/scene_001.mp4", file_size=1024, verified=False)
        self.assertFalse(asset.verified)
        asset2 = self.assets.upsert(
            job.id,
            "C:/Videos/Assets/scene_001.mp4",
            file_size=4656983,
            duration=4.096,
            sha256="abc123",
            width=864,
            height=496,
            format_name="mp4",
            verified=True,
        )
        self.assertTrue(asset2.verified)
        self.assertEqual(self.assets.count_verified(proj.id), 1)

        self.settings.set("concurrency", "2")
        self.assertEqual(self.settings.get("concurrency"), "2")
        self.assertEqual(self.settings.get_all(), {"concurrency": "2"})
        self.assertTrue(self.settings.delete("concurrency"))
        self.assertIsNone(self.settings.get("concurrency"))

        bus = EventBus()
        seen: list[str] = []
        unsub = bus.subscribe("job.updated", lambda e: seen.append(e.payload["state"]))
        bus.publish("job.updated", {"state": "PROCESSING"})
        unsub()
        bus.publish("job.updated", {"state": "COMPLETED"})
        self.assertEqual(seen, ["PROCESSING"])


if __name__ == "__main__":
    unittest.main()
