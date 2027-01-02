"""Main application window with sidebar navigation, event bridge, and startup recovery."""

from __future__ import annotations

from PyQt6.QtCore import QCoreApplication, QThread, QTimer
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from dreamina_controller.adapters.dreamina import DreaminaAdapter
from dreamina_controller.core.config import AppConfig
from dreamina_controller.core.database import Database
from dreamina_controller.core.events import EventBus
from dreamina_controller.core.i18n import set_language, tr
from dreamina_controller.core.logger import shutdown_logging
from dreamina_controller.repositories import AssetRepository, JobRepository, SettingsRepository
from dreamina_controller.scheduler import JobScheduler
from dreamina_controller.services import (
    DownloadService,
    GenerationService,
    ProjectService,
    RecoveryReport,
    RecoveryService,
)
from dreamina_controller.ui.async_worker import UiEventBridge, run_in_background
from dreamina_controller.ui.dashboard import DashboardWidget
from dreamina_controller.ui.generation_monitor import GenerationMonitorWidget
from dreamina_controller.ui.project_editor import ProjectEditorWidget
from dreamina_controller.ui.settings import SettingsWidget


class MainWindow(QMainWindow):
    """Top-level Dreamina Controller desktop window."""

    def __init__(
        self,
        *,
        config: AppConfig,
        db: Database,
        event_bus: EventBus,
        adapter: DreaminaAdapter,
        project_service: ProjectService,
        generation_service: GenerationService,
        download_service: DownloadService,
        recovery_service: RecoveryService,
        scheduler: JobScheduler,
        job_repo: JobRepository,
        asset_repo: AssetRepository,
        settings_repo: SettingsRepository,
        auto_bootstrap: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._db = db
        self._event_bus = event_bus
        self._adapter = adapter
        self._project_service = project_service
        self._generation_service = generation_service
        self._download_service = download_service
        self._recovery_service = recovery_service
        self._scheduler = scheduler
        self._job_repo = job_repo
        self._asset_repo = asset_repo
        self._settings_repo = settings_repo
        self._workers: list[QThread] = []
        self._closing = False
        set_language(self._config.language)

        self.setWindowTitle(tr("app.window_title"))
        self.resize(1240, 780)
        self.setMinimumSize(980, 640)

        self._event_bridge = UiEventBridge(event_bus, parent=self)
        self._event_bridge.event_received.connect(self._on_bus_event)

        self._build_ui()

        # Refresh elapsed timers gently when jobs are active
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(2000)
        self._elapsed_timer.timeout.connect(self._on_periodic_tick)
        self._elapsed_timer.start()

        if auto_bootstrap:
            self._bootstrap_timer = QTimer(self)
            self._bootstrap_timer.setSingleShot(True)
            self._bootstrap_timer.setInterval(50)
            self._bootstrap_timer.timeout.connect(self._bootstrap_async)
            self._bootstrap_timer.start()
        else:
            self._bootstrap_timer = None

    def _build_ui(self) -> None:
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Left Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(210)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(12, 18, 12, 16)
        sb_layout.setSpacing(6)

        self.brand_lbl = QLabel(tr("app.brand"))
        self.brand_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #F4F6F8; padding: 4px 6px;")
        sb_layout.addWidget(self.brand_lbl)

        self.sub_brand_lbl = QLabel(tr("app.sub_brand"))
        self.sub_brand_lbl.setObjectName("MutedLabel")
        self.sub_brand_lbl.setStyleSheet("color: #8B949E; font-size: 11px; padding: 0 6px 12px 6px;")
        sb_layout.addWidget(self.sub_brand_lbl)

        self.nav_buttons: list[QPushButton] = []
        self._nav_keys = [
            "nav.dashboard",
            "nav.video_studio",
            "nav.image_studio",
            "nav.monitor",
            "nav.settings",
        ]
        for idx, key in enumerate(self._nav_keys):
            btn = QPushButton(tr(key))
            btn.setObjectName("NavButton")
            btn.setProperty("active", "true" if idx == 0 else "false")
            btn.clicked.connect(lambda _checked=False, page=idx: self.switch_page(page))
            sb_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        sb_layout.addStretch()
        self.sidebar_footer = QLabel(tr("app.ready"))
        self.sidebar_footer.setObjectName("MutedLabel")
        self.sidebar_footer.setWordWrap(True)
        sb_layout.addWidget(self.sidebar_footer)
        layout.addWidget(sidebar)

        # Stacked Screens
        self.stack = QStackedWidget()
        self.dashboard_page = DashboardWidget(
            adapter=self._adapter,
            project_service=self._project_service,
            asset_repo=self._asset_repo,
            on_open_project=self._open_project_in_editor,
            on_auth_changed=self._on_auth_changed,
            on_connection_updated=self._on_connection_updated,
        )
        self.video_studio_page = ProjectEditorWidget(
            config=self._config,
            adapter=self._adapter,
            project_service=self._project_service,
            generation_service=self._generation_service,
            asset_repo=self._asset_repo,
            settings_repo=self._settings_repo,
            media_type="video",
            on_generation_started=self._on_generation_started,
            on_projects_changed=self._on_projects_changed,
        )
        self.image_studio_page = ProjectEditorWidget(
            config=self._config,
            adapter=self._adapter,
            project_service=self._project_service,
            generation_service=self._generation_service,
            asset_repo=self._asset_repo,
            settings_repo=self._settings_repo,
            media_type="image",
            on_generation_started=self._on_generation_started,
            on_projects_changed=self._on_projects_changed,
        )
        # Backward-compatible alias for existing callers/tests
        self.project_editor_page = self.video_studio_page

        self.monitor_page = GenerationMonitorWidget(
            project_service=self._project_service,
            job_repo=self._job_repo,
            asset_repo=self._asset_repo,
            generation_service=self._generation_service,
            download_service=self._download_service,
            recovery_service=self._recovery_service,
            scheduler=self._scheduler,
        )
        self.settings_page = SettingsWidget(
            config=self._config,
            adapter=self._adapter,
            scheduler=self._scheduler,
            settings_repo=self._settings_repo,
            on_settings_saved=self._on_settings_saved,
            on_auth_changed=self._on_auth_changed,
            on_language_changed=self._on_language_changed,
        )

        self.stack.addWidget(self.dashboard_page)
        self.stack.addWidget(self.video_studio_page)
        self.stack.addWidget(self.image_studio_page)
        self.stack.addWidget(self.monitor_page)
        self.stack.addWidget(self.settings_page)
        layout.addWidget(self.stack, stretch=1)

        self.setCentralWidget(central)
        self.statusBar().showMessage(tr("app.ready"))

    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("app.window_title"))
        self.brand_lbl.setText(tr("app.brand"))
        self.sub_brand_lbl.setText(tr("app.sub_brand"))
        for btn, key in zip(self.nav_buttons, self._nav_keys):
            btn.setText(tr(key))
        self.sidebar_footer.setText(tr("app.ready"))
        self.dashboard_page.retranslate_ui()
        self.video_studio_page.retranslate_ui()
        self.image_studio_page.retranslate_ui()
        self.monitor_page.retranslate_ui()
        self.settings_page.retranslate_ui()
        self.statusBar().showMessage(tr("app.ready"))

    def switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for idx, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", "true" if idx == index else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index == 0:
            self.dashboard_page.refresh_metrics()
        elif index == 1:
            self.video_studio_page.refresh_scenes_only()
        elif index == 2:
            self.image_studio_page.refresh_scenes_only()
        elif index == 3:
            self.monitor_page.refresh_table()
        elif index == 4 and self.settings_page.cli_version_lbl.text() == "-":
            self.settings_page._test_connection()

    def _bootstrap_async(self) -> None:
        if self._closing:
            return
        self.dashboard_page.refresh_all()
        self.video_studio_page.load_capabilities_async(refresh=False)
        self.image_studio_page.load_capabilities_async(refresh=False)
        self.statusBar().showMessage(tr("status.running_recovery"))

        def _done(report: RecoveryReport) -> None:
            summary_parts: list[str] = []
            if report.interrupted_submitting:
                summary_parts.append(tr("status.recovery_interrupted", count=report.interrupted_submitting))
            if report.reconciled_processing:
                summary_parts.append(tr("status.recovery_resumed", count=report.reconciled_processing))
            if report.reconciled_completed:
                summary_parts.append(tr("status.recovery_completed", count=report.reconciled_completed))
            if report.resumed_downloading:
                summary_parts.append(tr("status.recovery_downloads", count=report.resumed_downloading))
            if report.unresolved_unknown:
                summary_parts.append(tr("status.recovery_unknown", count=report.unresolved_unknown))

            if summary_parts:
                msg = tr("status.recovery_summary", summary=", ".join(summary_parts))
            else:
                msg = tr("status.recovery_none")
            self.statusBar().showMessage(msg)
            self.sidebar_footer.setText(msg)
            self.dashboard_page.refresh_metrics()
            self.monitor_page.refresh_filters_and_table()

            # Auto-resume scheduler if there are active PROCESSING or COMPLETED jobs
            if (
                report.processing_count > 0
                or report.reconciled_completed > 0
                or report.resumed_downloading > 0
            ):
                self._generation_service.start_batch(None)

            if report.unresolved_unknown > 0:
                QMessageBox.warning(
                    self,
                    tr("dialog.manual_reconcile.title"),
                    tr("dialog.manual_reconcile.body", count=report.unresolved_unknown),
                )

        def _fail(err: str) -> None:
            self.statusBar().showMessage(tr("status.recovery_failed", err=err))

        run_in_background(
            self,
            lambda: self._generation_service.recover_on_startup(reconcile_remote=True),
            on_success=_done,
            on_error=_fail,
            active_workers=self._workers,
        )

    def _open_project_in_editor(self, project_id: int) -> None:
        proj = self._project_service.get_project(project_id)
        if proj and proj.media_type == "image":
            self.image_studio_page.select_project(project_id)
            self.switch_page(2)
        else:
            self.video_studio_page.select_project(project_id)
            self.switch_page(1)

    def _on_generation_started(self, project_id: int) -> None:
        self.monitor_page.select_project(project_id)
        self.switch_page(3)
        self.statusBar().showMessage(tr("status.batch_started"))

    def _on_projects_changed(self) -> None:
        self.dashboard_page.refresh_metrics()
        self.monitor_page.refresh_filters_and_table()

    def _on_connection_updated(self, status) -> None:
        tier = None
        if status.account_info:
            tier = status.account_info.vip_level or ("VIP" if status.account_info.is_vip else "Free")
        self.video_studio_page.set_account_tier(tier, logged_in=status.logged_in)
        self.image_studio_page.set_account_tier(tier, logged_in=status.logged_in)

    def _on_language_changed(self, _lang: str) -> None:
        self.retranslate_ui()

    def _on_settings_saved(self) -> None:
        self.dashboard_page.refresh_connection_async()
        self.video_studio_page.load_capabilities_async(refresh=True)
        self.image_studio_page.load_capabilities_async(refresh=True)
        self.statusBar().showMessage(tr("status.settings_saved"))

    def _on_auth_changed(self) -> None:
        self.dashboard_page.refresh_connection_async()
        self.video_studio_page.load_capabilities_async(refresh=True)
        self.image_studio_page.load_capabilities_async(refresh=True)
        self.statusBar().showMessage(tr("status.auth_updated"))

    def _on_bus_event(self, event_name: str, payload: dict) -> None:
        if self._closing:
            return
        if event_name == "job.state_changed":
            self.dashboard_page.refresh_metrics()
            self.video_studio_page.refresh_scenes_only()
            self.image_studio_page.refresh_scenes_only()
            self.monitor_page.refresh_table()
            scene = payload.get("scene_number")
            to_st = payload.get("to_status")
            self.statusBar().showMessage(
                tr("status.scene_transition", scene=scene, status=to_st)
                if scene
                else tr("status.job_transition", status=to_st)
            )
        elif event_name == "asset.verified":
            self.dashboard_page.refresh_metrics()
            self.video_studio_page.refresh_scenes_only()
            self.image_studio_page.refresh_scenes_only()
            self.monitor_page.refresh_table()
            self.statusBar().showMessage(
                tr(
                    "status.asset_verified",
                    scene=payload.get("scene_number", 0),
                    path=payload.get("file_path", ""),
                )
            )
        elif event_name == "scheduler.auth_required":
            self.statusBar().showMessage(tr("status.auth_required", msg=payload.get("message", "")))
        elif event_name == "scheduler.stopped":
            self.monitor_page.refresh_table()
            reason = payload.get("reason")
            if reason == "job_failed":
                err = payload.get("error_message") or ""
                self.statusBar().showMessage(tr("status.batch_stopped_failed", err=err))
            elif reason == "user_stopped":
                self.statusBar().showMessage(tr("status.batch_stopped"))
        elif event_name in ("scheduler.started", "scheduler.paused", "scheduler.resumed"):
            self.monitor_page.refresh_table()

    def _on_periodic_tick(self) -> None:
        if self._scheduler.is_running and self.stack.currentIndex() == 3:
            self.monitor_page.refresh_table()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self._closing = True
        if self._bootstrap_timer is not None:
            self._bootstrap_timer.stop()
        self._elapsed_timer.stop()
        self._event_bridge.close()
        self._generation_service.stop_scheduler(wait=True)
        all_workers = (
            list(self._workers)
            + list(self.dashboard_page._workers)
            + list(self.video_studio_page._workers)
            + list(self.image_studio_page._workers)
            + list(self.monitor_page._workers)
            + list(self.settings_page._workers)
        )
        for worker in all_workers:
            worker.wait(5000)
        QCoreApplication.processEvents()
        self._db.close()
        shutdown_logging()
        super().closeEvent(event)
