"""Screen 3: Generation Monitor for tracking batch jobs, retries, and outputs."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QUrl
from PyQt6.QtGui import QColor, QDesktopServices
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dreamina_controller.core.i18n import tr
from dreamina_controller.models import GenerationJob, JobStatus
from dreamina_controller.repositories import JobRepository
from dreamina_controller.scheduler import JobScheduler
from dreamina_controller.services import DownloadService, GenerationService, ProjectService, RecoveryService
from dreamina_controller.ui.async_worker import run_in_background
from dreamina_controller.ui.theme import (
    format_elapsed,
    format_prompt_preview,
    format_timestamp_short,
    status_color,
)


class GenerationMonitorWidget(QWidget):
    """Real-time job queue monitor with filtering, pause/resume, retry, and recovery controls."""

    def __init__(
        self,
        *,
        project_service: ProjectService,
        job_repo: JobRepository,
        generation_service: GenerationService,
        download_service: DownloadService,
        recovery_service: RecoveryService,
        scheduler: JobScheduler,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._project_service = project_service
        self._job_repo = job_repo
        self._generation_service = generation_service
        self._download_service = download_service
        self._recovery_service = recovery_service
        self._scheduler = scheduler
        self._workers: list[QThread] = []
        self._jobs: list[GenerationJob] = []

        self._build_ui()
        self.retranslate_ui()
        self.refresh_filters_and_table()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        header = QHBoxLayout()
        self.title_lbl = QLabel()
        self.title_lbl.setObjectName("PageTitle")
        header.addWidget(self.title_lbl)
        header.addStretch()

        self.queue_state_lbl = QLabel()
        self.queue_state_lbl.setObjectName("MutedLabel")
        header.addWidget(self.queue_state_lbl)
        root.addLayout(header)

        # Toolbar
        toolbar = QHBoxLayout()
        self.project_lbl = QLabel()
        toolbar.addWidget(self.project_lbl)
        self.project_filter_combo = QComboBox()
        self.project_filter_combo.setMinimumWidth(180)
        self.project_filter_combo.currentIndexChanged.connect(self.refresh_table)
        toolbar.addWidget(self.project_filter_combo)

        self.status_lbl = QLabel()
        toolbar.addWidget(self.status_lbl)
        self.status_filter_combo = QComboBox()
        self.status_filter_combo.addItem(tr("monitor.all_statuses"), None)
        for st in JobStatus:
            self.status_filter_combo.addItem(st.value, st)
        self.status_filter_combo.currentIndexChanged.connect(self.refresh_table)
        toolbar.addWidget(self.status_filter_combo)

        toolbar.addStretch()

        self.start_btn = QPushButton()
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.clicked.connect(self._start_queue)
        self.pause_btn = QPushButton()
        self.pause_btn.clicked.connect(self._pause_queue)
        self.resume_btn = QPushButton()
        self.resume_btn.clicked.connect(self._resume_queue)
        self.stop_btn = QPushButton()
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.clicked.connect(self._stop_queue)
        self.open_folder_btn = QPushButton()
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self.refresh_table)

        for btn in (
            self.start_btn,
            self.pause_btn,
            self.resume_btn,
            self.stop_btn,
            self.open_folder_btn,
            self.refresh_btn,
        ):
            toolbar.addWidget(btn)
        root.addLayout(toolbar)

        # Monitor Table
        self.table = QTableWidget(0, 7)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self.table, stretch=1)

        # Bottom row action bar
        bottom = QHBoxLayout()
        self.retry_btn = QPushButton()
        self.retry_btn.clicked.connect(self._retry_selected)
        self.retry_all_btn = QPushButton()
        self.retry_all_btn.clicked.connect(self._retry_all_failed)
        self.redownload_btn = QPushButton()
        self.redownload_btn.clicked.connect(self._redownload_selected)
        self.reconcile_btn = QPushButton()
        self.reconcile_btn.clicked.connect(self._reconcile_selected)
        self.reset_unknown_btn = QPushButton()
        self.reset_unknown_btn.setObjectName("DangerButton")
        self.reset_unknown_btn.clicked.connect(self._reset_unknown_selected)
        self.cancel_btn = QPushButton()
        self.cancel_btn.clicked.connect(self._cancel_selected)
        self.error_detail_btn = QPushButton()
        self.error_detail_btn.clicked.connect(self._view_error_detail)

        for btn in (
            self.retry_btn,
            self.retry_all_btn,
            self.redownload_btn,
            self.reconcile_btn,
            self.reset_unknown_btn,
            self.cancel_btn,
            self.error_detail_btn,
        ):
            bottom.addWidget(btn)
        bottom.addStretch()
        root.addLayout(bottom)

    def retranslate_ui(self) -> None:
        self.title_lbl.setText(tr("monitor.title"))
        self.project_lbl.setText(tr("monitor.project_lbl"))
        self.status_lbl.setText(tr("monitor.status_lbl"))
        if self.status_filter_combo.count() > 0:
            self.status_filter_combo.setItemText(0, tr("monitor.all_statuses"))
        if self.project_filter_combo.count() > 0 and self.project_filter_combo.itemData(0) is None:
            self.project_filter_combo.setItemText(0, tr("monitor.all_projects"))
        self.start_btn.setText(tr("monitor.start_queue"))
        self.pause_btn.setText(tr("monitor.pause"))
        self.resume_btn.setText(tr("monitor.resume"))
        self.stop_btn.setText(tr("monitor.stop_queue"))
        self.open_folder_btn.setText(tr("monitor.open_folder"))
        self.refresh_btn.setText(tr("common.refresh"))
        self.table.setHorizontalHeaderLabels(
            [
                tr("monitor.table.scene"),
                tr("monitor.table.prompt"),
                tr("monitor.table.task_id"),
                tr("monitor.table.status"),
                tr("monitor.table.submitted"),
                tr("monitor.table.elapsed"),
                tr("monitor.table.action"),
            ]
        )
        self.retry_btn.setText(tr("monitor.retry"))
        self.retry_all_btn.setText(tr("monitor.retry_all_failed"))
        self.redownload_btn.setText(tr("monitor.redownload"))
        self.reconcile_btn.setText(tr("monitor.reconcile"))
        self.reset_unknown_btn.setText(tr("monitor.reset_unknown"))
        self.cancel_btn.setText(tr("monitor.cancel_job"))
        self.error_detail_btn.setText(tr("monitor.view_error"))
        self.refresh_table()

    def select_project(self, project_id: int) -> None:
        self.refresh_filters_and_table(select_project_id=project_id)

    def refresh_filters_and_table(self, select_project_id: int | None = None) -> None:
        current_id = select_project_id if select_project_id is not None else self.project_filter_combo.currentData()
        projects = self._project_service.list_projects()

        self.project_filter_combo.blockSignals(True)
        self.project_filter_combo.clear()
        self.project_filter_combo.addItem(tr("monitor.all_projects"), None)
        target_idx = 0
        for idx, proj in enumerate(projects, start=1):
            self.project_filter_combo.addItem(proj.name, proj.id)
            if current_id is not None and proj.id == current_id:
                target_idx = idx
        self.project_filter_combo.setCurrentIndex(target_idx)
        self.project_filter_combo.blockSignals(False)
        self.refresh_table()

    def refresh_table(self) -> None:
        proj_id = self.project_filter_combo.currentData()
        status_filter = self.status_filter_combo.currentData()

        if proj_id is not None:
            jobs = self._project_service.list_scenes(int(proj_id), status=status_filter)
        else:
            all_jobs: list[GenerationJob] = []
            for p in self._project_service.list_projects():
                all_jobs.extend(self._project_service.list_scenes(p.id, status=status_filter))
            jobs = all_jobs

        self._jobs = jobs
        self._update_queue_label()

        selected_id = self._selected_job().id if self._selected_job() else None
        self.table.setRowCount(len(jobs))
        for row, job in enumerate(jobs):
            proj = self._project_service.get_project(job.project_id)
            kind_tag = "IMG" if proj and proj.media_type == "image" else "VID"
            action_hint = self._action_hint(job)
            prompt_item = QTableWidgetItem(format_prompt_preview(job.prompt))
            prompt_item.setToolTip(job.prompt)
            end_ts = job.completed_at
            if end_ts is None and job.status in (
                JobStatus.FAILED,
                JobStatus.CANCELLED,
                JobStatus.VERIFIED,
                JobStatus.COMPLETED,
                JobStatus.UNKNOWN,
            ):
                end_ts = job.updated_at

            items = [
                QTableWidgetItem(f"{job.scene_number:03d} [{kind_tag}]"),
                prompt_item,
                QTableWidgetItem(job.task_id or "-"),
                QTableWidgetItem(job.status.value),
                QTableWidgetItem(format_timestamp_short(job.submitted_at)),
                QTableWidgetItem(format_elapsed(job.submitted_at, end_ts)),
                QTableWidgetItem(action_hint),
            ]
            items[3].setForeground(QColor(status_color(job.status)))
            for col, item in enumerate(items):
                item.setData(Qt.ItemDataRole.UserRole, job.id)
                self.table.setItem(row, col, item)
            if selected_id is not None and job.id == selected_id:
                self.table.selectRow(row)

    def _update_queue_label(self) -> None:
        running = self._scheduler.is_running
        paused = self._scheduler.is_paused
        if running:
            state = (
                tr("monitor.queue.paused")
                if paused
                else tr("monitor.queue.running", concurrency=self._scheduler.concurrency)
            )
            self.queue_state_lbl.setStyleSheet("color: #58A6FF;")
        elif self._scheduler.last_stop_reason == "job_failed" and any(
            j.status == JobStatus.FAILED for j in self._jobs
        ):
            state = tr("monitor.queue.stopped_failed")
            self.queue_state_lbl.setStyleSheet("color: #F85149; font-weight: 600;")
        elif self._scheduler.last_stop_reason == "user_stopped":
            state = tr("monitor.queue.stopped")
            self.queue_state_lbl.setStyleSheet("color: #D29922;")
        else:
            state = tr("monitor.queue.idle")
            self.queue_state_lbl.setStyleSheet("color: #9AA0A6;")
        self.queue_state_lbl.setText(tr("monitor.queue_lbl", state=state))

        self.start_btn.setEnabled(not running)
        self.pause_btn.setEnabled(running and not paused)
        self.resume_btn.setEnabled(running and paused)
        self.stop_btn.setEnabled(running)

    @staticmethod
    def _action_hint(job: GenerationJob) -> str:
        if job.status == JobStatus.FAILED:
            return tr("monitor.hint.retry_dl") if job.resource_id else tr("monitor.hint.retry_err")
        if job.status == JobStatus.UNKNOWN:
            return tr("monitor.hint.reconcile")
        if job.status == JobStatus.VERIFIED:
            return tr("monitor.hint.verified")
        if job.status == JobStatus.PROCESSING:
            return tr("monitor.hint.polling")
        return "-"

    def _selected_job(self) -> GenerationJob | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._jobs):
            return self._job_repo.get_by_id(self._jobs[row].id)
        return None

    def _start_queue(self) -> None:
        proj_id = self.project_filter_combo.currentData()
        self._generation_service.start_batch(int(proj_id) if proj_id is not None else None)
        self._update_queue_label()

    def _pause_queue(self) -> None:
        self._generation_service.pause_batch()
        self._update_queue_label()

    def _resume_queue(self) -> None:
        if not self._scheduler.is_running:
            self._start_queue()
        else:
            self._generation_service.resume_batch()
        self._update_queue_label()

    def _stop_queue(self) -> None:
        self._generation_service.stop_batch()
        self._update_queue_label()

    def _open_output_folder(self) -> None:
        proj_id = self.project_filter_combo.currentData()
        if proj_id is None and self._jobs:
            proj_id = self._jobs[0].project_id
        if proj_id is None:
            return
        proj = self._project_service.get_project(int(proj_id))
        if proj:
            out = Path(proj.output_dir)
            out.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))

    def _retry_selected(self) -> None:
        job = self._selected_job()
        if not job:
            return
        try:
            self._generation_service.retry_job(job.id)
            if not self._scheduler.is_running:
                self._generation_service.start_batch(job.project_id)
            self.refresh_table()
        except Exception as exc:
            QMessageBox.warning(self, tr("monitor.dlg.retry_failed"), str(exc))

    def _retry_all_failed(self) -> None:
        proj_id = self.project_filter_combo.currentData()
        pid = int(proj_id) if proj_id is not None else None
        try:
            count = self._generation_service.retry_all_failed(pid)
            if count == 0:
                QMessageBox.information(
                    self, tr("monitor.retry_all_failed"), tr("monitor.dlg.no_failed_jobs")
                )
                return
            if not self._scheduler.is_running:
                self._generation_service.start_batch(pid)
            self.refresh_table()
        except Exception as exc:
            QMessageBox.warning(self, tr("monitor.dlg.retry_failed"), str(exc))

    def _redownload_selected(self) -> None:
        job = self._selected_job()
        if not job:
            return
        if not job.resource_id:
            QMessageBox.information(
                self, tr("monitor.dlg.redownload_title"), tr("monitor.dlg.no_resource_id")
            )
            return
        run_in_background(
            self,
            lambda: self._download_service.retry_download_sync(job.id),
            on_success=lambda _res: self.refresh_table(),
            on_error=lambda err: QMessageBox.warning(self, tr("monitor.dlg.download_failed"), err),
            active_workers=self._workers,
        )

    def _reconcile_selected(self) -> None:
        job = self._selected_job()
        if not job or job.status != JobStatus.UNKNOWN:
            QMessageBox.information(
                self,
                tr("monitor.dlg.reconcile_title"),
                tr("monitor.dlg.select_unknown_reconcile"),
            )
            return
        run_in_background(
            self,
            lambda: self._recovery_service.reconcile_unknown_job(job.id),
            on_success=lambda _res: self.refresh_table(),
            on_error=lambda err: QMessageBox.warning(self, tr("monitor.dlg.reconcile_failed"), err),
            active_workers=self._workers,
        )

    def _reset_unknown_selected(self) -> None:
        job = self._selected_job()
        if not job or job.status != JobStatus.UNKNOWN:
            QMessageBox.information(
                self, tr("monitor.dlg.reset_title"), tr("monitor.dlg.select_unknown_first")
            )
            return
        reply = QMessageBox.question(
            self,
            tr("monitor.dlg.confirm_reset_title"),
            tr("monitor.dlg.confirm_reset_body", scene=job.scene_number, task_id=job.task_id),
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._generation_service.manual_requeue_unknown(job.id)
        self.refresh_table()

    def _cancel_selected(self) -> None:
        job = self._selected_job()
        if not job:
            return
        try:
            self._generation_service.cancel_job(job.id)
            self.refresh_table()
        except Exception as exc:
            QMessageBox.warning(self, tr("monitor.dlg.cancel_failed"), str(exc))

    def _view_error_detail(self) -> None:
        job = self._selected_job()
        if not job:
            return
        msg = job.error_message or tr("monitor.dlg.no_error")
        QMessageBox.information(
            self,
            tr("monitor.dlg.details_title", scene=job.scene_number),
            tr(
                "monitor.dlg.details_body",
                status=job.status.value,
                task_id=job.task_id or "-",
                node_id=job.dreamina_node_id or "-",
                resource_id=job.resource_id or "-",
                msg=msg,
            ),
        )
