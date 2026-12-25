"""Screen 4: Settings for CLI path, concurrency, polling interval, storage, and logging."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QThread, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from dreamina_controller.adapters.dreamina import (
    ConnectionStatus,
    DreaminaAdapter,
    detect_cli_executable,
)
from dreamina_controller.core.config import AppConfig
from dreamina_controller.repositories import SettingsRepository
from dreamina_controller.scheduler import JobScheduler
from dreamina_controller.ui.async_worker import run_in_background
from dreamina_controller.ui.auth_dialog import run_login_dialog, run_logout_flow


class SettingsWidget(QWidget):
    """Application settings persisted to SQLite app_settings and applied live."""

    def __init__(
        self,
        *,
        config: AppConfig,
        adapter: DreaminaAdapter,
        scheduler: JobScheduler,
        settings_repo: SettingsRepository,
        on_settings_saved: Callable[[], None] | None = None,
        on_auth_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._adapter = adapter
        self._scheduler = scheduler
        self._settings_repo = settings_repo
        self._on_settings_saved = on_settings_saved
        self._on_auth_changed = on_auth_changed
        self._workers: list[QThread] = []

        self._build_ui()
        self.load_from_config()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(16)

        header = QHBoxLayout()
        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addStretch()
        root.addLayout(header)

        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(18, 18, 18, 18)
        form.setSpacing(12)

        # CLI Path row
        cli_row = QHBoxLayout()
        self.cli_path_edit = QLineEdit()
        self.cli_path_edit.setPlaceholderText("Auto-detect dreamina-canvas.exe")
        browse_cli_btn = QPushButton("Browse...")
        browse_cli_btn.clicked.connect(self._browse_cli)
        auto_cli_btn = QPushButton("Auto-Detect")
        auto_cli_btn.clicked.connect(self._auto_detect_cli)
        cli_row.addWidget(self.cli_path_edit, stretch=1)
        cli_row.addWidget(browse_cli_btn)
        cli_row.addWidget(auto_cli_btn)
        form.addRow("Dreamina CLI Path:", cli_row)

        # Version & Auth status readout + Test Connection / Sign In / Sign Out
        status_row = QHBoxLayout()
        self.cli_version_lbl = QLabel("-")
        self.auth_status_lbl = QLabel("-")
        self.test_conn_btn = QPushButton("Test Connection")
        self.test_conn_btn.clicked.connect(self._test_connection)
        self.login_btn = QPushButton("Sign In")
        self.login_btn.setObjectName("PrimaryButton")
        self.login_btn.clicked.connect(self._handle_login)
        self.logout_btn = QPushButton("Sign Out")
        self.logout_btn.clicked.connect(self._handle_logout)
        status_row.addWidget(self.cli_version_lbl)
        status_row.addWidget(QLabel("  |  "))
        status_row.addWidget(self.auth_status_lbl, stretch=1)
        status_row.addWidget(self.test_conn_btn)
        status_row.addWidget(self.login_btn)
        status_row.addWidget(self.logout_btn)
        form.addRow("CLI & Auth Status:", status_row)

        # Concurrency & Polling & Timeout
        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setRange(1, 10)
        form.addRow("Concurrency Limit:", self.concurrency_spin)

        self.polling_spin = QSpinBox()
        self.polling_spin.setRange(5, 60)
        self.polling_spin.setSuffix(" s")
        form.addRow("Polling Interval:", self.polling_spin)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(30, 600)
        self.timeout_spin.setSuffix(" s")
        form.addRow("CLI Timeout:", self.timeout_spin)

        # Default Download Directory
        dl_row = QHBoxLayout()
        self.output_dir_edit = QLineEdit()
        browse_out_btn = QPushButton("Browse...")
        browse_out_btn.clicked.connect(self._browse_output_dir)
        dl_row.addWidget(self.output_dir_edit, stretch=1)
        dl_row.addWidget(browse_out_btn)
        form.addRow("Default Download Directory:", dl_row)

        # Logging
        log_row = QHBoxLayout()
        self.log_level_combo = QComboBox()
        for lvl in ("INFO", "DEBUG", "WARNING", "ERROR"):
            self.log_level_combo.addItem(lvl, lvl)
        open_logs_btn = QPushButton("Open Logs Folder")
        open_logs_btn.clicked.connect(self._open_logs_folder)
        log_row.addWidget(self.log_level_combo)
        log_row.addWidget(open_logs_btn)
        log_row.addStretch()
        form.addRow("Logging:", log_row)

        root.addWidget(card)

        actions = QHBoxLayout()
        actions.addStretch()
        self.save_btn = QPushButton("Save Settings")
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.setMinimumHeight(36)
        self.save_btn.clicked.connect(self.save_settings)
        actions.addWidget(self.save_btn)
        root.addLayout(actions)
        root.addStretch()

    def load_from_config(self) -> None:
        saved = self._settings_repo.get_all()
        self.cli_path_edit.setText(saved.get("cli_path") or (self._config.cli_path or ""))
        self.concurrency_spin.setValue(int(saved.get("concurrency", self._config.concurrency)))
        self.polling_spin.setValue(int(float(saved.get("polling_interval_seconds", self._config.polling_interval_seconds))))
        self.timeout_spin.setValue(int(saved.get("cli_timeout_seconds", self._config.cli_timeout_seconds)))
        self.output_dir_edit.setText(saved.get("default_output_dir") or str(self._config.default_output_dir))
        log_level = saved.get("log_level", "INFO")
        idx = self.log_level_combo.findData(log_level)
        if idx >= 0:
            self.log_level_combo.setCurrentIndex(idx)

    def save_settings(self) -> None:
        cli_path = self.cli_path_edit.text().strip() or None
        concurrency = self.concurrency_spin.value()
        polling = self.polling_spin.value()
        timeout = self.timeout_spin.value()
        out_dir = self.output_dir_edit.text().strip() or str(self._config.default_output_dir)
        log_level_name = str(self.log_level_combo.currentData() or "INFO")

        self._settings_repo.set("cli_path", cli_path or "")
        self._settings_repo.set("concurrency", str(concurrency))
        self._settings_repo.set("polling_interval_seconds", str(polling))
        self._settings_repo.set("cli_timeout_seconds", str(timeout))
        self._settings_repo.set("default_output_dir", out_dir)
        self._settings_repo.set("log_level", log_level_name)

        self._config.cli_path = cli_path
        self._config.concurrency = concurrency
        self._config.polling_interval_seconds = float(polling)
        self._config.cli_timeout_seconds = timeout
        self._config.default_output_dir = Path(out_dir)

        self._adapter.set_cli_path(cli_path)
        self._scheduler.set_concurrency(concurrency)
        self._scheduler.set_polling_interval(float(polling))
        logging.getLogger("dreamina_controller").setLevel(getattr(logging, log_level_name, logging.INFO))

        if self._on_settings_saved:
            self._on_settings_saved()
        QMessageBox.information(self, "Settings Saved", "Configuration saved and applied.")

    def _browse_cli(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select dreamina-canvas.exe", "", "Executables (*.exe);;All Files (*.*)"
        )
        if path:
            self.cli_path_edit.setText(path)

    def _auto_detect_cli(self) -> None:
        try:
            detected = detect_cli_executable(None)
            self.cli_path_edit.setText(str(detected))
        except Exception as exc:
            QMessageBox.warning(self, "Auto-Detect Failed", str(exc))

    def _browse_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Default Download Directory")
        if folder:
            self.output_dir_edit.setText(folder)

    def _open_logs_folder(self) -> None:
        if self._config.log_dir:
            self._config.log_dir.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._config.log_dir)))

    def _test_connection(self) -> None:
        path = self.cli_path_edit.text().strip() or None
        self._adapter.set_cli_path(path)
        self.test_conn_btn.setEnabled(False)
        self.cli_version_lbl.setText("Checking...")

        def _done(st: ConnectionStatus) -> None:
            self.test_conn_btn.setEnabled(True)
            if st.cli_found and st.version_info:
                self.cli_version_lbl.setText(f"v{st.version_info.version}")
            else:
                self.cli_version_lbl.setText("Not Found")
            self.auth_status_lbl.setText("Authenticated" if st.logged_in else (st.error_message or "Not Signed In"))
            self.login_btn.setEnabled(st.cli_found and not st.logged_in)
            self.logout_btn.setEnabled(st.cli_found and st.logged_in)

        def _fail(err: str) -> None:
            self.test_conn_btn.setEnabled(True)
            self.cli_version_lbl.setText("Error")
            self.auth_status_lbl.setText(err)

        run_in_background(
            self,
            lambda: self._adapter.check_connection(verify_server_account=True),
            on_success=_done,
            on_error=_fail,
            active_workers=self._workers,
        )

    def _handle_login(self) -> None:
        self._adapter.set_cli_path(self.cli_path_edit.text().strip() or None)
        run_login_dialog(
            self,
            self._adapter,
            on_authenticated=self._on_auth_updated,
        )

    def _handle_logout(self) -> None:
        self._adapter.set_cli_path(self.cli_path_edit.text().strip() or None)
        run_logout_flow(
            self,
            self._adapter,
            self._workers,
            on_logged_out=self._on_auth_updated,
        )

    def _on_auth_updated(self) -> None:
        self._test_connection()
        if self._on_auth_changed is not None:
            self._on_auth_changed()
