"""Application composition root and PyQt6 entrypoint for Dreamina Controller."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from dreamina_controller.adapters.dreamina import DreaminaAdapter
from dreamina_controller.core import (
    AppConfig,
    Database,
    EventBus,
    configure_logging,
    normalize_language,
    set_language,
)
from dreamina_controller.repositories import (
    AssetRepository,
    JobRepository,
    ProjectRepository,
    SettingsRepository,
)
from dreamina_controller.scheduler import JobScheduler, JobStateMachine, JobWorker
from dreamina_controller.services import (
    DownloadService,
    GenerationService,
    ProjectService,
    RecoveryService,
)
from dreamina_controller.ui import DARK_THEME_QSS, MainWindow


def build_application_context(
    config: AppConfig | None = None,
    *,
    adapter: DreaminaAdapter | None = None,
) -> dict:
    """Wire persistence, adapter, scheduler, and services together cleanly."""
    cfg = config or AppConfig()
    cfg.ensure_directories()
    configure_logging(cfg.log_dir, level=logging.INFO)

    assert cfg.db_path is not None
    db = Database(cfg.db_path)
    db.migrate()

    project_repo = ProjectRepository(db)
    job_repo = JobRepository(db)
    asset_repo = AssetRepository(db)
    settings_repo = SettingsRepository(db)

    # Hydrate runtime config from persisted SQLite app_settings
    saved = settings_repo.get_all()
    if saved.get("cli_path"):
        cfg.cli_path = saved["cli_path"]
    if saved.get("concurrency"):
        cfg.concurrency = max(1, int(saved["concurrency"]))
    if saved.get("polling_interval_seconds"):
        cfg.polling_interval_seconds = max(1.0, float(saved["polling_interval_seconds"]))
    if saved.get("cli_timeout_seconds"):
        cfg.cli_timeout_seconds = max(30, int(saved["cli_timeout_seconds"]))
    if saved.get("default_output_dir"):
        cfg.default_output_dir = Path(saved["default_output_dir"])
    if saved.get("log_level"):
        logging.getLogger("dreamina_controller").setLevel(
            getattr(logging, saved["log_level"], logging.INFO)
        )
    if saved.get("language"):
        cfg.language = normalize_language(saved["language"])
    else:
        cfg.language = normalize_language(cfg.language)
    set_language(cfg.language)

    event_bus = EventBus()
    dreamina_adapter = adapter or DreaminaAdapter(
        cli_path=cfg.cli_path,
        profile=cfg.cli_profile,
        timeout_seconds=cfg.cli_timeout_seconds,
        download_timeout_seconds=cfg.download_timeout_seconds,
    )

    state_machine = JobStateMachine(job_repo, event_bus)
    download_service = DownloadService(
        adapter=dreamina_adapter,
        project_repo=project_repo,
        job_repo=job_repo,
        asset_repo=asset_repo,
        state_machine=state_machine,
        event_bus=event_bus,
    )
    worker = JobWorker(
        adapter=dreamina_adapter,
        project_repo=project_repo,
        job_repo=job_repo,
        state_machine=state_machine,
        event_bus=event_bus,
    )
    scheduler = JobScheduler(
        job_repo=job_repo,
        worker=worker,
        download_worker=download_service.download_and_verify_job,
        event_bus=event_bus,
        concurrency=cfg.concurrency,
        polling_interval_seconds=cfg.polling_interval_seconds,
    )
    project_service = ProjectService(project_repo, job_repo)
    recovery_service = RecoveryService(
        adapter=dreamina_adapter,
        project_repo=project_repo,
        job_repo=job_repo,
        asset_repo=asset_repo,
        state_machine=state_machine,
    )
    generation_service = GenerationService(
        job_repo=job_repo,
        state_machine=state_machine,
        scheduler=scheduler,
        recovery_service=recovery_service,
    )

    return {
        "config": cfg,
        "db": db,
        "event_bus": event_bus,
        "adapter": dreamina_adapter,
        "project_repo": project_repo,
        "job_repo": job_repo,
        "asset_repo": asset_repo,
        "settings_repo": settings_repo,
        "state_machine": state_machine,
        "worker": worker,
        "scheduler": scheduler,
        "project_service": project_service,
        "download_service": download_service,
        "recovery_service": recovery_service,
        "generation_service": generation_service,
    }


def main(argv: list[str] | None = None) -> int:
    """Launch the Dreamina Controller PyQt6 Desktop Application."""
    ctx = build_application_context()
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Dreamina Controller")
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_THEME_QSS)

    window = MainWindow(
        config=ctx["config"],
        db=ctx["db"],
        event_bus=ctx["event_bus"],
        adapter=ctx["adapter"],
        project_service=ctx["project_service"],
        generation_service=ctx["generation_service"],
        download_service=ctx["download_service"],
        recovery_service=ctx["recovery_service"],
        scheduler=ctx["scheduler"],
        job_repo=ctx["job_repo"],
        asset_repo=ctx["asset_repo"],
        settings_repo=ctx["settings_repo"],
    )
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
