"""Screen 1: Dashboard showing CLI health, auth state, and global project/job metrics."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import Qt, QThread
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from dreamina_controller.adapters.dreamina import ConnectionStatus, DreaminaAdapter
from dreamina_controller.repositories import AssetRepository
from dreamina_controller.services import ProjectService
from dreamina_controller.ui.async_worker import run_in_background
from dreamina_controller.ui.auth_dialog import run_login_dialog, run_logout_flow


class DashboardWidget(QWidget):
    """Displays Dreamina CLI status, authentication, and batch job summary counters."""

    def __init__(
        self,
        *,
        adapter: DreaminaAdapter,
        project_service: ProjectService,
        asset_repo: AssetRepository,
        on_open_project: Callable[[int], None] | None = None,
        on_auth_changed: Callable[[], None] | None = None,
        on_connection_updated: Callable[[ConnectionStatus], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._adapter = adapter
        self._project_service = project_service
        self._asset_repo = asset_repo
        self._on_open_project = on_open_project
        self._on_auth_changed = on_auth_changed
        self._on_connection_updated = on_connection_updated
        self._workers: list[QThread] = []
        self._checking_connection = False

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(16)

        header = QHBoxLayout()
        title = QLabel("Dashboard")
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addStretch()

        self.login_btn = QPushButton("Sign In")
        self.login_btn.setObjectName("PrimaryButton")
        self.login_btn.setEnabled(False)
        self.login_btn.clicked.connect(self._handle_login)
        header.addWidget(self.login_btn)

        self.logout_btn = QPushButton("Sign Out")
        self.logout_btn.setEnabled(False)
        self.logout_btn.clicked.connect(self._handle_logout)
        header.addWidget(self.logout_btn)

        self.refresh_btn = QPushButton("Refresh Status")
        self.refresh_btn.clicked.connect(self.refresh_all)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        # Connection & Authentication Card
        conn_card = QFrame()
        conn_card.setObjectName("Card")
        conn_layout = QGridLayout(conn_card)
        conn_layout.setContentsMargins(16, 14, 16, 14)
        conn_layout.setHorizontalSpacing(24)
        conn_layout.setVerticalSpacing(8)

        self.cli_status_lbl = QLabel("Checking Dreamina CLI...")
        self.cli_path_lbl = QLabel("-")
        self.cli_path_lbl.setObjectName("MutedLabel")
        self.auth_status_lbl = QLabel("Checking...")
        self.account_detail_lbl = QLabel("-")
        self.account_detail_lbl.setObjectName("MutedLabel")
        self.error_banner_lbl = QLabel("")
        self.error_banner_lbl.setWordWrap(True)
        self.error_banner_lbl.setStyleSheet("color: #F85149;")
        self.error_banner_lbl.hide()

        conn_layout.addWidget(QLabel("<b>Dreamina CLI Connection:</b>"), 0, 0)
        conn_layout.addWidget(self.cli_status_lbl, 0, 1)
        conn_layout.addWidget(QLabel("<b>Authentication Status:</b>"), 0, 2)
        conn_layout.addWidget(self.auth_status_lbl, 0, 3)

        conn_layout.addWidget(QLabel("<b>Executable / Version:</b>"), 1, 0)
        conn_layout.addWidget(self.cli_path_lbl, 1, 1)
        conn_layout.addWidget(QLabel("<b>Account / Credits:</b>"), 1, 2)
        conn_layout.addWidget(self.account_detail_lbl, 1, 3)

        conn_layout.addWidget(self.error_banner_lbl, 2, 0, 1, 4)
        conn_layout.setColumnStretch(1, 1)
        conn_layout.setColumnStretch(3, 1)
        root.addWidget(conn_card)

        # Metrics Grid
        metrics_grid = QGridLayout()
        metrics_grid.setSpacing(12)
        self._metric_labels: dict[str, QLabel] = {}
        cards = [
            ("projects", "Total Projects", "#EAECEF"),
            ("total_scenes", "Total Scenes", "#EAECEF"),
            ("completed", "Completed", "#56D364"),
            ("processing", "Processing", "#58A6FF"),
            ("pending", "Pending", "#9AA0A6"),
            ("failed", "Failed / Unknown", "#F85149"),
            ("downloaded", "Downloaded (Verified)", "#3FB950"),
        ]
        for idx, (key, label_text, color) in enumerate(cards):
            card = QFrame()
            card.setObjectName("Card")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 12, 14, 12)
            lbl_name = QLabel(label_text)
            lbl_name.setObjectName("MutedLabel")
            lbl_val = QLabel("0")
            lbl_val.setObjectName("MetricValue")
            lbl_val.setStyleSheet(f"color: {color}; font-size: 24px; font-weight: 700;")
            card_layout.addWidget(lbl_name)
            card_layout.addWidget(lbl_val)
            self._metric_labels[key] = lbl_val
            metrics_grid.addWidget(card, idx // 4, idx % 4)
        root.addLayout(metrics_grid)

        # Recent Projects Card
        projects_card = QFrame()
        projects_card.setObjectName("Card")
        proj_layout = QVBoxLayout(projects_card)
        proj_layout.setContentsMargins(16, 14, 16, 14)
        proj_title = QLabel("Projects")
        proj_title.setObjectName("SectionTitle")
        proj_layout.addWidget(proj_title)

        self.projects_list = QListWidget()
        self.projects_list.itemDoubleClicked.connect(self._handle_project_double_click)
        proj_layout.addWidget(self.projects_list)

        hint = QLabel("Double-click a project to open it in Project Editor.")
        hint.setObjectName("MutedLabel")
        proj_layout.addWidget(hint)
        root.addWidget(projects_card, stretch=1)

    def refresh_all(self) -> None:
        self.refresh_metrics()
        self.refresh_connection_async()

    def refresh_metrics(self) -> None:
        """Refresh fast SQLite-backed counters immediately without touching CLI."""
        projects = self._project_service.list_projects()
        stats = self._project_service.get_project_stats(None)
        verified_assets = self._asset_repo.count_verified(None)

        self._metric_labels["projects"].setText(str(len(projects)))
        self._metric_labels["total_scenes"].setText(str(stats.total))
        self._metric_labels["completed"].setText(str(stats.completed + stats.verified))
        self._metric_labels["processing"].setText(str(stats.submitting + stats.processing))
        self._metric_labels["pending"].setText(str(stats.pending + stats.retry_wait))
        self._metric_labels["failed"].setText(str(stats.failed + stats.unknown))
        self._metric_labels["downloaded"].setText(str(verified_assets))

        self.projects_list.clear()
        for proj in projects:
            p_stats = self._project_service.get_project_stats(proj.id)
            kind_tag = "Image" if proj.media_type == "image" else "Video"
            item = QListWidgetItem(
                f"[{kind_tag}] {proj.name}   —   {p_stats.total} scenes "
                f"(Verified: {p_stats.verified}, Processing: {p_stats.processing}, Failed: {p_stats.failed})   |   {proj.output_dir}"
            )
            item.setData(Qt.ItemDataRole.UserRole, proj.id)
            self.projects_list.addItem(item)

    def refresh_connection_async(self) -> None:
        """Query Dreamina CLI health & account on a background thread."""
        if self._checking_connection:
            return
        self._checking_connection = True
        self.refresh_btn.setEnabled(False)
        self.cli_status_lbl.setText("Checking...")

        def _done(status: ConnectionStatus) -> None:
            self._checking_connection = False
            self.refresh_btn.setEnabled(True)
            self._apply_connection_status(status)

        def _fail(err: str) -> None:
            self._checking_connection = False
            self.refresh_btn.setEnabled(True)
            self.cli_status_lbl.setText("Error")
            self.cli_status_lbl.setStyleSheet("color: #F85149; font-weight: 600;")
            self.error_banner_lbl.setText(err)
            self.error_banner_lbl.show()

        run_in_background(
            self,
            lambda: self._adapter.check_connection(verify_server_account=True),
            on_success=_done,
            on_error=_fail,
            active_workers=self._workers,
        )

    def _apply_connection_status(self, status: ConnectionStatus) -> None:
        if status.cli_found:
            ver = status.version_info.version if status.version_info else "?"
            seedance_txt = "Seedance ready" if status.seedance_available else "Seedance unverified"
            self.cli_status_lbl.setText(f"Connected ({seedance_txt})")
            self.cli_status_lbl.setStyleSheet("color: #3FB950; font-weight: 600;")
            self.cli_path_lbl.setText(f"{status.executable_path}  (v{ver})")
        else:
            self.cli_status_lbl.setText("CLI Not Found")
            self.cli_status_lbl.setStyleSheet("color: #F85149; font-weight: 600;")
            self.cli_path_lbl.setText("Not installed / path not configured")

        if status.logged_in:
            self.auth_status_lbl.setText("Authenticated")
            self.auth_status_lbl.setStyleSheet("color: #3FB950; font-weight: 600;")
            if status.account_info:
                credits_txt = status.account_info.available_credits or "?"
                vip_txt = status.account_info.vip_level or ("VIP" if status.account_info.is_vip else "Free")
                self.account_detail_lbl.setText(
                    f"{status.account_info.display_name or status.account_info.user_id} | "
                    f"Credits: {credits_txt} | Tier: {vip_txt}"
                )
            else:
                self.account_detail_lbl.setText("Signed in")
        else:
            self.auth_status_lbl.setText("Not Signed In")
            self.auth_status_lbl.setStyleSheet("color: #D29922; font-weight: 600;")
            self.account_detail_lbl.setText("Click 'Sign In' to authorize Dreamina CLI")

        self.login_btn.setEnabled(status.cli_found and not status.logged_in)
        self.logout_btn.setEnabled(status.cli_found and status.logged_in)

        if status.error_message:
            self.error_banner_lbl.setText(status.error_message)
            self.error_banner_lbl.show()
        else:
            self.error_banner_lbl.hide()

        if self._on_connection_updated is not None:
            self._on_connection_updated(status)

    def _handle_login(self) -> None:
        run_login_dialog(
            self,
            self._adapter,
            on_authenticated=self._notify_auth_changed,
        )

    def _handle_logout(self) -> None:
        run_logout_flow(
            self,
            self._adapter,
            self._workers,
            on_logged_out=self._notify_auth_changed,
        )

    def _notify_auth_changed(self) -> None:
        if self._on_auth_changed is not None:
            self._on_auth_changed()
        else:
            self.refresh_connection_async()

    def _handle_project_double_click(self, item: QListWidgetItem) -> None:
        project_id = item.data(Qt.ItemDataRole.UserRole)
        if project_id is not None and self._on_open_project is not None:
            self._on_open_project(int(project_id))
