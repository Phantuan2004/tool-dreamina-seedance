"""Screen 3: Generation Monitor for tracking batch jobs, retries, and outputs."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from dreamina_controller.core.i18n import tr
from dreamina_controller.models import GenerationJob, JobStatus
from dreamina_controller.repositories import AssetRepository, JobRepository
from dreamina_controller.scheduler import JobScheduler
from dreamina_controller.services import DownloadService, GenerationService, ProjectService, RecoveryService
from dreamina_controller.ui.async_worker import run_in_background
from dreamina_controller.ui.theme import (
    format_elapsed,
    format_prompt_preview,
    format_timestamp_short,
    status_color,
)


class GenerationMonitorPane(QWidget):
    """Single media-type (image or video) job queue monitor with preview and recovery controls."""

    IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"})
    VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".webm", ".mkv", ".avi"})

    def __init__(
        self,
        *,
        media_type: str,
        project_service: ProjectService,
        job_repo: JobRepository,
        asset_repo: AssetRepository | None = None,
        generation_service: GenerationService,
        download_service: DownloadService,
        recovery_service: RecoveryService,
        scheduler: JobScheduler,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._media_type = media_type
        self._project_service = project_service
        self._job_repo = job_repo
        self._asset_repo = asset_repo
        self._generation_service = generation_service
        self._download_service = download_service
        self._recovery_service = recovery_service
        self._scheduler = scheduler
        self._workers: list[QThread] = []
        self._jobs: list[GenerationJob] = []
        self._current_preview_path: str | None = None
        self._media_player = None
        self._audio_output = None
        self._video_widget = None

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

        # Monitor Table + Compact Result Preview Panel
        splitter = QSplitter(Qt.Orientation.Horizontal)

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
        self.table.itemSelectionChanged.connect(self._update_preview_panel)
        splitter.addWidget(self.table)

        self.preview_group = QGroupBox()
        self.preview_group.setMinimumWidth(300)
        self.preview_group.setMaximumWidth(420)
        pv_layout = QVBoxLayout(self.preview_group)
        pv_layout.setSpacing(8)

        self.preview_scene_lbl = QLabel("-")
        self.preview_scene_lbl.setStyleSheet("font-weight: 600;")
        pv_layout.addWidget(self.preview_scene_lbl)

        self.preview_stack = QStackedWidget()
        self.preview_stack.setMinimumHeight(210)
        self.preview_stack.setStyleSheet("background-color: #0D1117; border-radius: 6px;")

        self.preview_placeholder_lbl = QLabel()
        self.preview_placeholder_lbl.setObjectName("MutedLabel")
        self.preview_placeholder_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_placeholder_lbl.setWordWrap(True)
        self.preview_placeholder_lbl.setContentsMargins(12, 12, 12, 12)
        self.preview_stack.addWidget(self.preview_placeholder_lbl)

        self.preview_image_lbl = QLabel()
        self.preview_image_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_image_lbl.setMinimumHeight(210)
        self.preview_stack.addWidget(self.preview_image_lbl)

        video_container = QWidget()
        vc_layout = QVBoxLayout(video_container)
        vc_layout.setContentsMargins(0, 0, 0, 0)
        vc_layout.setSpacing(4)
        self._init_video_player(vc_layout)
        self.preview_stack.addWidget(video_container)

        pv_layout.addWidget(self.preview_stack, stretch=1)

        self.preview_link_lbl = QLabel("-")
        self.preview_link_lbl.setOpenExternalLinks(True)
        self.preview_link_lbl.setWordWrap(True)
        pv_layout.addWidget(self.preview_link_lbl)

        self.preview_meta_lbl = QLabel("-")
        self.preview_meta_lbl.setObjectName("MutedLabel")
        pv_layout.addWidget(self.preview_meta_lbl)

        pv_btns = QHBoxLayout()
        self.preview_open_btn = QPushButton()
        self.preview_open_btn.clicked.connect(self._open_preview_file)
        self.preview_open_btn.setEnabled(False)
        self.preview_copy_btn = QPushButton()
        self.preview_copy_btn.clicked.connect(self._copy_preview_path)
        self.preview_copy_btn.setEnabled(False)
        pv_btns.addWidget(self.preview_open_btn)
        pv_btns.addWidget(self.preview_copy_btn)
        pv_layout.addLayout(pv_btns)

        splitter.addWidget(self.preview_group)
        splitter.setStretchFactor(0, 7)
        splitter.setStretchFactor(1, 3)
        root.addWidget(splitter, stretch=1)

        # Bottom row action bar
        bottom = QHBoxLayout()
        self.retry_btn = QPushButton()
        self.retry_btn.clicked.connect(self._retry_selected)
        self.regenerate_btn = QPushButton()
        self.regenerate_btn.setObjectName("PrimaryButton")
        self.regenerate_btn.clicked.connect(self._regenerate_selected)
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
            self.regenerate_btn,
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
            all_key = "monitor.all_images" if self._media_type == "image" else "monitor.all_videos"
            self.project_filter_combo.setItemText(0, tr(all_key))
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
        self.regenerate_btn.setText(tr("monitor.regenerate"))
        self.retry_all_btn.setText(tr("monitor.retry_all_failed"))
        self.redownload_btn.setText(tr("monitor.redownload"))
        self.reconcile_btn.setText(tr("monitor.reconcile"))
        self.reset_unknown_btn.setText(tr("monitor.reset_unknown"))
        self.cancel_btn.setText(tr("monitor.cancel_job"))
        self.error_detail_btn.setText(tr("monitor.view_error"))
        self.preview_group.setTitle(tr("monitor.preview.title"))
        self.preview_open_btn.setText(tr("monitor.preview.open_file"))
        self.preview_copy_btn.setText(tr("monitor.preview.copy_link"))
        if self.video_play_btn is not None:
            self.video_play_btn.setText(tr("monitor.preview.play"))
        self.refresh_table()

    def select_project(self, project_id: int) -> None:
        self.refresh_filters_and_table(select_project_id=project_id)

    def refresh_filters_and_table(self, select_project_id: int | None = None) -> None:
        current_id = select_project_id if select_project_id is not None else self.project_filter_combo.currentData()
        projects = [
            p for p in self._project_service.list_projects() if p.media_type == self._media_type
        ]

        self.project_filter_combo.blockSignals(True)
        self.project_filter_combo.clear()
        all_key = "monitor.all_images" if self._media_type == "image" else "monitor.all_videos"
        self.project_filter_combo.addItem(tr(all_key), None)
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
            proj = self._project_service.get_project(int(proj_id))
            jobs = (
                self._project_service.list_scenes(int(proj_id), status=status_filter)
                if proj and proj.media_type == self._media_type
                else []
            )
        else:
            all_jobs: list[GenerationJob] = []
            for p in self._project_service.list_projects():
                if p.media_type == self._media_type:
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
        self._update_preview_panel()

    def _init_video_player(self, layout: QVBoxLayout) -> None:
        self.video_play_btn: QPushButton | None = None
        try:
            from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
            from PyQt6.QtMultimediaWidgets import QVideoWidget

            self._video_widget = QVideoWidget()
            self._video_widget.setMinimumHeight(180)
            self._audio_output = QAudioOutput(self)
            self._media_player = QMediaPlayer(self)
            self._media_player.setAudioOutput(self._audio_output)
            self._media_player.setVideoOutput(self._video_widget)
            layout.addWidget(self._video_widget, stretch=1)

            self.video_play_btn = QPushButton()
            self.video_play_btn.clicked.connect(self._toggle_video_playback)
            layout.addWidget(self.video_play_btn)
        except Exception:
            self._video_widget = None
            self._media_player = None
            self._audio_output = None
            fallback = QLabel("Video preview unavailable")
            fallback.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(fallback, stretch=1)

    def _stop_video_player(self) -> None:
        if self._media_player is not None:
            try:
                self._media_player.stop()
                self._media_player.setSource(QUrl())
            except Exception:
                pass
        if self.video_play_btn is not None:
            self.video_play_btn.setText(tr("monitor.preview.play"))

    def _toggle_video_playback(self) -> None:
        if self._media_player is None or self.video_play_btn is None:
            return
        try:
            from PyQt6.QtMultimedia import QMediaPlayer

            if self._media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self._media_player.pause()
                self.video_play_btn.setText(tr("monitor.preview.play"))
            else:
                self._media_player.play()
                self.video_play_btn.setText(tr("monitor.preview.pause"))
        except Exception:
            pass

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._stop_video_player()
        super().hideEvent(event)

    def _resolve_asset_for_job(self, job: GenerationJob):
        if self._asset_repo is None:
            return None
        return self._asset_repo.get_by_job_id(job.id)

    def _update_preview_panel(self) -> None:
        job = self._selected_job()
        self._stop_video_player()
        self._current_preview_path = None
        self.preview_open_btn.setEnabled(False)
        self.preview_copy_btn.setEnabled(False)

        if job is None:
            self.preview_scene_lbl.setText("-")
            self.preview_link_lbl.setText("-")
            self.preview_meta_lbl.setText("-")
            self.preview_placeholder_lbl.setText(tr("monitor.preview.empty"))
            self.preview_stack.setCurrentIndex(0)
            return

        proj = self._project_service.get_project(job.project_id)
        kind_tag = "IMG" if proj and proj.media_type == "image" else "VID"
        self.preview_scene_lbl.setText(f"Scene {job.scene_number:03d} [{kind_tag}] · {job.status.value}")

        asset = self._resolve_asset_for_job(job)
        if asset is None or not asset.file_path:
            self.preview_link_lbl.setText("-")
            self.preview_meta_lbl.setText(job.error_message[:120] if job.error_message else "-")
            self.preview_placeholder_lbl.setText(
                tr("monitor.preview.not_ready", status=job.status.value)
            )
            self.preview_stack.setCurrentIndex(0)
            return

        file_path = Path(asset.file_path)
        if not file_path.is_file():
            self.preview_link_lbl.setText(str(file_path))
            self.preview_meta_lbl.setText("-")
            self.preview_placeholder_lbl.setText(
                tr("monitor.preview.missing_file", path=str(file_path))
            )
            self.preview_stack.setCurrentIndex(0)
            return

        self._current_preview_path = str(file_path)
        self.preview_open_btn.setEnabled(True)
        self.preview_copy_btn.setEnabled(True)
        file_url = QUrl.fromLocalFile(str(file_path)).toString()
        self.preview_link_lbl.setText(f'<a href="{file_url}" style="color: #58A6FF;">{file_path.name}</a>')
        self.preview_link_lbl.setToolTip(str(file_path))

        size_mb = file_path.stat().st_size / (1024 * 1024)
        meta_parts = [f"{size_mb:.2f} MB"]
        if asset.duration is not None and asset.duration > 0:
            meta_parts.append(f"{asset.duration:.1f}s")
        self.preview_meta_lbl.setText(" · ".join(meta_parts))

        ext = file_path.suffix.lower()
        if ext in self.IMAGE_EXTENSIONS:
            pix = QPixmap(str(file_path))
            if not pix.isNull():
                scaled = pix.scaled(
                    320,
                    220,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.preview_image_lbl.setPixmap(scaled)
                self.preview_stack.setCurrentIndex(1)
                return

        if ext in self.VIDEO_EXTENSIONS and self._media_player is not None:
            try:
                self._media_player.setSource(QUrl.fromLocalFile(str(file_path)))
                self._media_player.pause()
                self.preview_stack.setCurrentIndex(2)
                return
            except Exception:
                pass

        self.preview_placeholder_lbl.setText(str(file_path.name))
        self.preview_stack.setCurrentIndex(0)

    def _open_preview_file(self) -> None:
        if not self._current_preview_path:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(self._current_preview_path))

    def _copy_preview_path(self) -> None:
        if not self._current_preview_path:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._current_preview_path)
            self.preview_copy_btn.setText(tr("monitor.preview.copied"))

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

    def _regenerate_selected(self) -> None:
        job = self._selected_job()
        if not job:
            return
        try:
            self._generation_service.retry_job(job.id, force_regenerate=True)
            if not self._scheduler.is_running:
                self._generation_service.start_batch(job.project_id)
            self.refresh_table()
        except Exception as exc:
            QMessageBox.warning(self, tr("monitor.dlg.retry_failed"), str(exc))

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
            if pid is not None:
                count = self._generation_service.retry_all_failed(
                    pid, include_unknown=True, force_regenerate=True
                )
            else:
                count = 0
                for p in self._project_service.list_projects():
                    if p.media_type == self._media_type:
                        count += self._generation_service.retry_all_failed(
                            p.id, include_unknown=True, force_regenerate=True
                        )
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


class GenerationMonitorWidget(QWidget):
    """Tabbed Generation Monitor separating Image and Video job queues."""

    def __init__(
        self,
        *,
        project_service: ProjectService,
        job_repo: JobRepository,
        asset_repo: AssetRepository | None = None,
        generation_service: GenerationService,
        download_service: DownloadService,
        recovery_service: RecoveryService,
        scheduler: JobScheduler,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._project_service = project_service

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.media_tabs = QTabWidget()
        self.image_pane = GenerationMonitorPane(
            media_type="image",
            project_service=project_service,
            job_repo=job_repo,
            asset_repo=asset_repo,
            generation_service=generation_service,
            download_service=download_service,
            recovery_service=recovery_service,
            scheduler=scheduler,
        )
        self.video_pane = GenerationMonitorPane(
            media_type="video",
            project_service=project_service,
            job_repo=job_repo,
            asset_repo=asset_repo,
            generation_service=generation_service,
            download_service=download_service,
            recovery_service=recovery_service,
            scheduler=scheduler,
        )
        self.media_tabs.addTab(self.image_pane, tr("monitor.tab.image"))
        self.media_tabs.addTab(self.video_pane, tr("monitor.tab.video"))
        root.addWidget(self.media_tabs)

    def current_pane(self) -> GenerationMonitorPane:
        return self.image_pane if self.media_tabs.currentIndex() == 0 else self.video_pane

    def select_project(self, project_id: int) -> None:
        proj = self._project_service.get_project(project_id)
        if proj and proj.media_type == "image":
            self.media_tabs.setCurrentWidget(self.image_pane)
            self.image_pane.select_project(project_id)
        else:
            self.media_tabs.setCurrentWidget(self.video_pane)
            self.video_pane.select_project(project_id)

    def refresh_filters_and_table(self, select_project_id: int | None = None) -> None:
        self.image_pane.refresh_filters_and_table(select_project_id=select_project_id)
        self.video_pane.refresh_filters_and_table(select_project_id=select_project_id)
        if select_project_id is not None:
            proj = self._project_service.get_project(select_project_id)
            if proj:
                self.media_tabs.setCurrentWidget(
                    self.image_pane if proj.media_type == "image" else self.video_pane
                )

    def refresh_table(self) -> None:
        self.image_pane.refresh_table()
        self.video_pane.refresh_table()

    def retranslate_ui(self) -> None:
        self.media_tabs.setTabText(0, tr("monitor.tab.image"))
        self.media_tabs.setTabText(1, tr("monitor.tab.video"))
        self.image_pane.retranslate_ui()
        self.video_pane.retranslate_ui()

    @property
    def _workers(self) -> list[QThread]:
        return self.image_pane._workers + self.video_pane._workers

    def __getattr__(self, name: str):
        return getattr(self.current_pane(), name)
