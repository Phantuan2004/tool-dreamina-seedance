"""Screen 2: Project Editor for managing projects, prompts, and Seedance settings."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PyQt6.QtCore import Qt, QThread, QUrl
from PyQt6.QtGui import QColor, QDesktopServices
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dreamina_controller.adapters.dreamina import DreaminaAdapter, VideoModelSpec
from dreamina_controller.core.config import AppConfig
from dreamina_controller.models import GenerationJob, GenerationSettings, JobStatus, Project
from dreamina_controller.repositories import AssetRepository
from dreamina_controller.services import GenerationService, ProjectService, PromptImportItem
from dreamina_controller.ui.async_worker import run_in_background
from dreamina_controller.ui.theme import format_prompt_preview, status_color


class ProjectEditorWidget(QWidget):
    """Project management, prompt import/editing, and dynamic CLI capability config."""

    def __init__(
        self,
        *,
        config: AppConfig,
        adapter: DreaminaAdapter,
        project_service: ProjectService,
        generation_service: GenerationService,
        asset_repo: AssetRepository,
        media_type: str = "video",
        on_generation_started: Callable[[int], None] | None = None,
        on_projects_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._adapter = adapter
        self._project_service = project_service
        self._generation_service = generation_service
        self._asset_repo = asset_repo
        self._media_type = media_type if media_type in ("video", "image") else "video"
        self._on_generation_started = on_generation_started
        self._on_projects_changed = on_projects_changed

        self._workers: list[QThread] = []
        self._models_by_id: dict[str, VideoModelSpec] = {}
        self._account_tier: str | None = None
        self._current_project: Project | None = None
        self._scenes: list[GenerationJob] = []
        self._selected_job_id: int | None = None
        self._populating_controls = False

        self._build_ui()
        self.reload_projects()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        # Header + Project Controls
        top_bar = QHBoxLayout()
        screen_title = "Image Studio" if self._media_type == "image" else "Video Studio"
        title = QLabel(screen_title)
        title.setObjectName("PageTitle")
        top_bar.addWidget(title)

        self.tier_badge_lbl = QLabel("Account Tier: Checking...")
        self.tier_badge_lbl.setStyleSheet(
            "background-color: #23272F; color: #C7CDD6; border: 1px solid #353B47; "
            "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600;"
        )
        top_bar.addWidget(self.tier_badge_lbl)
        top_bar.addStretch()

        self.project_combo = QComboBox()
        self.project_combo.setMinimumWidth(220)
        self.project_combo.currentIndexChanged.connect(self._on_project_selected)
        top_bar.addWidget(self.project_combo)

        self.new_proj_btn = QPushButton("New Project")
        self.new_proj_btn.clicked.connect(self._create_project)
        self.rename_proj_btn = QPushButton("Rename")
        self.rename_proj_btn.clicked.connect(self._rename_project)
        self.delete_proj_btn = QPushButton("Delete")
        self.delete_proj_btn.setObjectName("DangerButton")
        self.delete_proj_btn.clicked.connect(self._delete_project)
        self.open_canvas_btn = QPushButton("Open Canvas Web")
        self.open_canvas_btn.clicked.connect(self._open_web_canvas)

        for btn in (self.new_proj_btn, self.rename_proj_btn, self.delete_proj_btn, self.open_canvas_btn):
            top_bar.addWidget(btn)
        root.addLayout(top_bar)

        # Output Directory Bar
        dir_card = QFrame()
        dir_card.setObjectName("Card")
        dir_layout = QHBoxLayout(dir_card)
        dir_layout.setContentsMargins(12, 8, 12, 8)
        dir_layout.addWidget(QLabel("Output Folder:"))
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setReadOnly(True)
        dir_layout.addWidget(self.output_dir_edit, stretch=1)
        self.browse_dir_btn = QPushButton("Choose Folder...")
        self.browse_dir_btn.clicked.connect(self._choose_output_dir)
        dir_layout.addWidget(self.browse_dir_btn)
        self.refresh_models_btn = QPushButton("Refresh CLI Models")
        self.refresh_models_btn.clicked.connect(lambda: self.load_capabilities_async(refresh=True))
        dir_layout.addWidget(self.refresh_models_btn)
        root.addWidget(dir_card)

        # Main Splitter: Left Prompt Table, Right Scene Editor
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(8)

        prompt_bar = QHBoxLayout()
        self.import_btn = QPushButton("Import Prompts (TXT/CSV/JSON)")
        self.import_btn.clicked.connect(self._import_prompts)
        self.add_scene_btn = QPushButton("Add Scene")
        self.add_scene_btn.clicked.connect(self._add_scene)
        self.del_scene_btn = QPushButton("Remove Scene")
        self.del_scene_btn.clicked.connect(self._delete_selected_scene)
        prompt_bar.addWidget(self.import_btn)
        prompt_bar.addWidget(self.add_scene_btn)
        prompt_bar.addWidget(self.del_scene_btn)
        prompt_bar.addStretch()
        left_layout.addLayout(prompt_bar)

        self.scene_table = QTableWidget(0, 7)
        self.scene_table.setHorizontalHeaderLabels(
            ["Scene", "Prompt", "Model", "Settings", "Status", "Task ID", "Output File"]
        )
        self.scene_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.scene_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.scene_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.scene_table.setAlternatingRowColors(True)
        self.scene_table.verticalHeader().setVisible(False)
        hdr = self.scene_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        self.scene_table.itemSelectionChanged.connect(self._on_scene_selection_changed)
        left_layout.addWidget(self.scene_table)

        splitter.addWidget(left_panel)

        # Right Panel: Prompt & Generation Configuration
        right_panel = QFrame()
        right_panel.setObjectName("Card")
        right_panel.setMinimumWidth(340)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(14, 14, 14, 14)
        right_layout.setSpacing(10)

        self.editor_title_lbl = QLabel("Scene Editor")
        self.editor_title_lbl.setObjectName("SectionTitle")
        right_layout.addWidget(self.editor_title_lbl)

        self.prompt_edit = QPlainTextEdit()
        prompt_hint = (
            "Enter image prompt for the selected scene..."
            if self._media_type == "image"
            else "Enter video prompt for the selected scene..."
        )
        self.prompt_edit.setPlaceholderText(prompt_hint)
        self.prompt_edit.setMaximumHeight(110)
        right_layout.addWidget(QLabel("Prompt:"))
        right_layout.addWidget(self.prompt_edit)

        cfg_title = (
            "Image Generation Settings (from CLI)"
            if self._media_type == "image"
            else "Video Generation Settings (from CLI)"
        )
        cfg_group = QGroupBox(cfg_title)
        self._cfg_form = QFormLayout(cfg_group)
        form = self._cfg_form
        form.setSpacing(8)

        self.model_combo = QComboBox()
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        self.mode_combo = QComboBox()
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.ratio_combo = QComboBox()
        self.resolution_combo = QComboBox()

        self.quality_label = QLabel("Quality:")
        self.quality_combo = QComboBox()
        self.background_label = QLabel("Background:")
        self.background_combo = QComboBox()

        self.duration_label = QLabel("Duration:")
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(4, 30)
        self.duration_spin.setValue(5)
        self.duration_spin.setSuffix(" s")

        self.count_label = QLabel("Count:")
        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 8)
        self.count_spin.setValue(1)

        self.credit_ceiling_spin = QSpinBox()
        self.credit_ceiling_spin.setRange(0, 100000)
        self.credit_ceiling_spin.setSpecialValueText("Auto (--yes)")
        self.credit_ceiling_spin.setValue(0)

        form.addRow("Model:", self.model_combo)
        form.addRow("Mode:", self.mode_combo)
        form.addRow("Aspect Ratio:", self.ratio_combo)
        form.addRow("Resolution:", self.resolution_combo)
        form.addRow(self.quality_label, self.quality_combo)
        form.addRow(self.background_label, self.background_combo)
        form.addRow(self.duration_label, self.duration_spin)
        form.addRow(self.count_label, self.count_spin)
        form.addRow("Credit Ceiling:", self.credit_ceiling_spin)
        right_layout.addWidget(cfg_group)

        is_video = self._media_type == "video"
        self.duration_label.setVisible(is_video)
        self.duration_spin.setVisible(is_video)
        self.quality_label.setVisible(False)
        self.quality_combo.setVisible(False)
        self.background_label.setVisible(False)
        self.background_combo.setVisible(False)

        self.cap_status_lbl = QLabel("Capabilities: loading from CLI...")
        self.cap_status_lbl.setObjectName("MutedLabel")
        self.cap_status_lbl.setWordWrap(True)
        right_layout.addWidget(self.cap_status_lbl)

        # Reference Images Box
        ref_group = QGroupBox("Reference Images")
        ref_layout = QVBoxLayout(ref_group)
        self.ref_hint_lbl = QLabel("")
        self.ref_hint_lbl.setObjectName("MutedLabel")
        self.ref_hint_lbl.setWordWrap(True)
        ref_layout.addWidget(self.ref_hint_lbl)

        self.ref_list = QListWidget()
        self.ref_list.setMaximumHeight(70)
        ref_layout.addWidget(self.ref_list)

        ref_btns = QHBoxLayout()
        self.add_ref_btn = QPushButton("Add Image...")
        self.add_ref_btn.clicked.connect(self._add_reference_image)
        self.clear_ref_btn = QPushButton("Clear")
        self.clear_ref_btn.clicked.connect(self.ref_list.clear)
        ref_btns.addWidget(self.add_ref_btn)
        ref_btns.addWidget(self.clear_ref_btn)
        ref_layout.addLayout(ref_btns)
        right_layout.addWidget(ref_group)

        edit_btns = QHBoxLayout()
        self.save_scene_btn = QPushButton("Save Scene")
        self.save_scene_btn.clicked.connect(self._save_selected_scene)
        self.apply_all_btn = QPushButton("Apply Settings to Pending")
        self.apply_all_btn.clicked.connect(self._apply_settings_to_pending)
        edit_btns.addWidget(self.save_scene_btn)
        edit_btns.addWidget(self.apply_all_btn)
        right_layout.addLayout(edit_btns)

        right_layout.addStretch()

        self.start_gen_btn = QPushButton("Start Batch Generation")
        self.start_gen_btn.setObjectName("PrimaryButton")
        self.start_gen_btn.setMinimumHeight(38)
        self.start_gen_btn.clicked.connect(self._start_generation)
        right_layout.addWidget(self.start_gen_btn)

        splitter.addWidget(right_panel)
        splitter.setSizes([640, 380])
        root.addWidget(splitter, stretch=1)

    def set_account_tier(self, tier_text: str | None, *, logged_in: bool = True) -> None:
        """Display the active Dreamina account plan/tier (e.g. ULTRA, MAESTRO, PRO)."""
        self._account_tier = tier_text
        if not logged_in:
            self.tier_badge_lbl.setText("Account: Not Signed In")
            self.tier_badge_lbl.setStyleSheet(
                "background-color: #23272F; color: #D29922; border: 1px solid #353B47; "
                "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600;"
            )
            return
        label = (tier_text or "Standard").upper()
        self.tier_badge_lbl.setText(f"Plan: {label}")
        self.tier_badge_lbl.setStyleSheet(
            "background-color: #23272F; color: #56D364; border: 1px solid #353B47; "
            "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600;"
        )

    def load_capabilities_async(self, *, refresh: bool = False) -> None:
        media_label = "image" if self._media_type == "image" else "video"
        self.cap_status_lbl.setText(f"Loading {media_label} model specs from Dreamina CLI...")
        self.refresh_models_btn.setEnabled(False)

        def _fetch() -> list[VideoModelSpec]:
            if self._media_type == "image":
                return self._adapter.list_image_models(refresh=refresh)
            if hasattr(self._adapter, "list_video_models"):
                return self._adapter.list_video_models(refresh=refresh, only_seedance=False)
            return self._adapter.list_seedance_models(refresh=refresh)

        def _done(models: list[VideoModelSpec]) -> None:
            self.refresh_models_btn.setEnabled(True)
            self._models_by_id = {m.model: m for m in models}
            self._populate_model_combo()
            if models:
                self.cap_status_lbl.setText(f"Loaded {len(models)} {media_label} model(s) from CLI.")
            else:
                self.cap_status_lbl.setText(f"No {media_label} models returned by CLI.")

        def _fail(err: str) -> None:
            self.refresh_models_btn.setEnabled(True)
            self.cap_status_lbl.setText(f"CLI capabilities unavailable: {err}")

        run_in_background(
            self,
            _fetch,
            on_success=_done,
            on_error=_fail,
            active_workers=self._workers,
        )

    def reload_projects(self, select_project_id: int | None = None) -> None:
        target_id = select_project_id
        if target_id is None and self._current_project is not None:
            target_id = self._current_project.id

        projects = self._project_service.list_projects(media_type=self._media_type)
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        selected_idx = 0
        for idx, proj in enumerate(projects):
            self.project_combo.addItem(proj.name, proj.id)
            if target_id is not None and proj.id == target_id:
                selected_idx = idx
        self.project_combo.blockSignals(False)

        if projects:
            self.project_combo.setCurrentIndex(selected_idx)
            self._load_project(projects[selected_idx].id)
        else:
            self._current_project = None
            self._scenes = []
            self.output_dir_edit.clear()
            self.scene_table.setRowCount(0)
            self._update_project_buttons_state()

    def select_project(self, project_id: int) -> None:
        self.reload_projects(select_project_id=project_id)

    def refresh_scenes_only(self) -> None:
        if self._current_project is not None:
            self._load_project(self._current_project.id, preserve_selection=True)

    def _load_project(self, project_id: int, *, preserve_selection: bool = False) -> None:
        proj = self._project_service.get_project(project_id)
        self._current_project = proj
        self._update_project_buttons_state()
        if proj is None:
            return

        self.output_dir_edit.setText(proj.output_dir)
        self._scenes = self._project_service.list_scenes(proj.id)
        prev_job_id = self._selected_job_id if preserve_selection else None

        self.scene_table.blockSignals(True)
        self.scene_table.setRowCount(len(self._scenes))
        row_to_select = 0 if self._scenes else -1
        for row, job in enumerate(self._scenes):
            s = job.settings
            asset = self._asset_repo.get_by_job_id(job.id)
            out_name = Path(asset.file_path).name if asset and asset.verified else "-"
            if self._media_type == "image":
                extras = [s.mode, s.ratio, s.resolution]
                if s.quality:
                    extras.append(s.quality)
                if s.background:
                    extras.append(s.background)
                if s.count > 1:
                    extras.append(f"x{s.count}")
                cfg_summary = " | ".join(extras)
            else:
                cfg_summary = f"{s.mode} | {s.ratio} | {s.resolution} | {s.duration}s"

            prompt_item = QTableWidgetItem(format_prompt_preview(job.prompt))
            prompt_item.setToolTip(job.prompt)
            items = [
                QTableWidgetItem(f"{job.scene_number:03d}"),
                prompt_item,
                QTableWidgetItem(job.model),
                QTableWidgetItem(cfg_summary),
                QTableWidgetItem(job.status.value),
                QTableWidgetItem(job.task_id or "-"),
                QTableWidgetItem(out_name),
            ]
            items[4].setForeground(QColor(status_color(job.status)))
            for col, item in enumerate(items):
                item.setData(Qt.ItemDataRole.UserRole, job.id)
                self.scene_table.setItem(row, col, item)
            if prev_job_id is not None and job.id == prev_job_id:
                row_to_select = row
        self.scene_table.blockSignals(False)

        if row_to_select >= 0:
            self.scene_table.selectRow(row_to_select)
            self._populate_editor_for_job(self._scenes[row_to_select])
        else:
            self._selected_job_id = None
            self.prompt_edit.clear()
            self.ref_list.clear()

    def _update_project_buttons_state(self) -> None:
        has_proj = self._current_project is not None
        self.rename_proj_btn.setEnabled(has_proj)
        self.delete_proj_btn.setEnabled(has_proj)
        self.browse_dir_btn.setEnabled(has_proj)
        self.import_btn.setEnabled(has_proj)
        self.add_scene_btn.setEnabled(has_proj)
        self.del_scene_btn.setEnabled(has_proj)
        self.start_gen_btn.setEnabled(has_proj)
        self.open_canvas_btn.setEnabled(
            bool(self._current_project and self._current_project.dreamina_web_url)
        )

    def _on_project_selected(self, index: int) -> None:
        proj_id = self.project_combo.itemData(index)
        if proj_id is not None:
            self._load_project(int(proj_id))

    def _on_scene_selection_changed(self) -> None:
        row = self.scene_table.currentRow()
        if 0 <= row < len(self._scenes):
            self._populate_editor_for_job(self._scenes[row])

    def _populate_editor_for_job(self, job: GenerationJob) -> None:
        self._selected_job_id = job.id
        self.editor_title_lbl.setText(f"Scene {job.scene_number:03d} ({job.status.value})")
        self.prompt_edit.setPlainText(job.prompt)

        settings = job.settings
        self._populating_controls = True
        try:
            self._select_or_insert_combo(self.model_combo, job.model)
            self._populate_mode_combo(job.model, settings.mode)
            self._populate_mode_constraints(job.model, settings.mode, settings)
            self.credit_ceiling_spin.setValue(settings.credit_ceiling or 0)
            self.ref_list.clear()
            for ref in settings.reference_images:
                self.ref_list.addItem(ref)
        finally:
            self._populating_controls = False

        editable = job.status in (JobStatus.PENDING, JobStatus.FAILED, JobStatus.CANCELLED)
        self.prompt_edit.setReadOnly(not editable)
        self.save_scene_btn.setEnabled(editable)

    def _populate_model_combo(self) -> None:
        current_model = self.model_combo.currentData() or self.model_combo.currentText()
        self._populating_controls = True
        try:
            self.model_combo.clear()
            for model_id, spec in self._models_by_id.items():
                self.model_combo.addItem(f"{spec.display_name} ({model_id})", model_id)
            if current_model:
                self._select_or_insert_combo(self.model_combo, str(current_model))
            elif self.model_combo.count() > 0:
                self.model_combo.setCurrentIndex(0)
        finally:
            self._populating_controls = False
        self._on_model_changed()

    def _on_model_changed(self) -> None:
        if self._populating_controls:
            return
        model_id = str(self.model_combo.currentData() or self.model_combo.currentText())
        default_mode = "t2i" if self._media_type == "image" else "t2v"
        current_mode = str(self.mode_combo.currentData() or self.mode_combo.currentText() or default_mode)
        self._populate_mode_combo(model_id, current_mode)
        self._on_mode_changed()

    def _populate_mode_combo(self, model_id: str, preferred_mode: str) -> None:
        spec = self._models_by_id.get(model_id)
        self.mode_combo.blockSignals(True)
        self.mode_combo.clear()
        if spec:
            for mode_name in spec.mode_names:
                self.mode_combo.addItem(mode_name, mode_name)
        else:
            fallbacks = ("t2i", "i2i") if self._media_type == "image" else ("t2v", "first_last_frame", "m2v")
            for fallback in fallbacks:
                self.mode_combo.addItem(fallback, fallback)
        self._select_or_insert_combo(self.mode_combo, preferred_mode)
        self.mode_combo.blockSignals(False)

    def _on_mode_changed(self) -> None:
        if self._populating_controls:
            return
        model_id = str(self.model_combo.currentData() or self.model_combo.currentText())
        default_mode = "t2i" if self._media_type == "image" else "t2v"
        mode_name = str(self.mode_combo.currentData() or self.mode_combo.currentText() or default_mode)
        self._populate_mode_constraints(model_id, mode_name, None)

    def _populate_mode_constraints(
        self,
        model_id: str,
        mode_name: str,
        settings: GenerationSettings | None,
    ) -> None:
        spec = self._models_by_id.get(model_id)
        mode_specs = spec.matching_modes(mode_name) if spec else []
        chosen = mode_specs[0] if mode_specs else None

        default_ratio = (chosen.default_ratio if chosen else None) or ("1:1" if self._media_type == "image" else "16:9")
        default_res = (chosen.default_resolution if chosen else None) or ("2K" if self._media_type == "image" else "720p")

        prev_ratio = settings.ratio if settings else (str(self.ratio_combo.currentData() or self.ratio_combo.currentText()) or default_ratio)
        prev_res = settings.resolution if settings else (str(self.resolution_combo.currentData() or self.resolution_combo.currentText()) or default_res)
        prev_dur = settings.duration if settings else self.duration_spin.value()
        prev_count = settings.count if settings else self.count_spin.value()
        prev_quality = settings.quality if settings else (str(self.quality_combo.currentData() or "") or None)
        prev_bg = settings.background if settings else (str(self.background_combo.currentData() or "") or None)

        self.ratio_combo.clear()
        ratios = chosen.ratios if chosen and chosen.ratios else (("1:1", "16:9", "9:16") if self._media_type == "image" else ("16:9", "9:16", "1:1"))
        for r in ratios:
            self.ratio_combo.addItem(r, r)
        self._select_or_insert_combo(self.ratio_combo, prev_ratio if prev_ratio in ratios else default_ratio)

        self.resolution_combo.clear()
        resolutions = chosen.resolutions if chosen and chosen.resolutions else (("1K", "2K") if self._media_type == "image" else ("480p", "720p"))
        vip_res_lower = {v.lower() for v in (chosen.vip_resolutions if chosen else ())}
        for r in resolutions:
            label = f"{r} [VIP]" if r.lower() in vip_res_lower else r
            self.resolution_combo.addItem(label, r)
        self._select_or_insert_combo(
            self.resolution_combo,
            prev_res if any(r.lower() == prev_res.lower() for r in resolutions) else default_res,
            case_insensitive=True,
        )

        # Quality (image models like GPT Image)
        qualities = chosen.qualities if chosen else ()
        has_quality = len(qualities) > 0
        self.quality_label.setVisible(has_quality)
        self.quality_combo.setVisible(has_quality)
        self.quality_combo.clear()
        if has_quality:
            for q in qualities:
                self.quality_combo.addItem(q, q)
            target_q = prev_quality if (prev_quality and prev_quality in qualities) else (chosen.default_quality or qualities[0])
            self._select_or_insert_combo(self.quality_combo, target_q, case_insensitive=True)

        # Background (image models like Nano Banana 3, Seedream 5.5)
        backgrounds = chosen.backgrounds if chosen else ()
        has_bg = len(backgrounds) > 0
        self.background_label.setVisible(has_bg)
        self.background_combo.setVisible(has_bg)
        self.background_combo.clear()
        if has_bg:
            for bg in backgrounds:
                self.background_combo.addItem(bg, bg)
            target_bg = prev_bg if (prev_bg and prev_bg in backgrounds) else (chosen.default_background or backgrounds[0])
            self._select_or_insert_combo(self.background_combo, target_bg, case_insensitive=True)

        # Duration (video only)
        if self._media_type == "video":
            dur_range = chosen.duration_range if chosen else (4, 15, 1)
            if dur_range:
                min_d, max_d, step_d = dur_range
                self.duration_spin.setRange(min_d, max_d)
                self.duration_spin.setSingleStep(step_d)
                self.duration_spin.setValue(max(min_d, min(max_d, prev_dur)))

        # Output count
        min_c = chosen.min_count if chosen else 1
        max_c = chosen.max_count if chosen else 1
        self.count_spin.setRange(min_c, max_c)
        self.count_spin.setEnabled(max_c > min_c)
        self.count_spin.setValue(max(min_c, min(max_c, prev_count)))

        max_refs = max(
            (m.references.max_total for m in mode_specs),
            default=(0 if mode_name in ("t2v", "t2i") else 2),
        )
        refs_allowed = max_refs > 0
        self.add_ref_btn.setEnabled(refs_allowed)
        self.clear_ref_btn.setEnabled(refs_allowed)
        if not refs_allowed:
            alt = "i2i" if self._media_type == "image" else "first_last_frame or m2v"
            self.ref_hint_lbl.setText(
                f"Mode '{mode_name}' does not support reference images. Switch to {alt}."
            )
        else:
            self.ref_hint_lbl.setText(f"Supports up to {max_refs} reference image(s) in '{mode_name}'.")

    @staticmethod
    def _select_or_insert_combo(
        combo: QComboBox,
        value: str,
        *,
        case_insensitive: bool = False,
    ) -> None:
        for i in range(combo.count()):
            item_val = str(combo.itemData(i) or combo.itemText(i))
            if item_val == value or (case_insensitive and item_val.lower() == value.lower()):
                combo.setCurrentIndex(i)
                return
        combo.addItem(value, value)
        combo.setCurrentIndex(combo.count() - 1)

    def _current_editor_settings(self) -> tuple[str, GenerationSettings]:
        fallback_model = "seedream_5.5" if self._media_type == "image" else "seedance_2.0_fast"
        fallback_mode = "t2i" if self._media_type == "image" else "t2v"
        fallback_ratio = "1:1" if self._media_type == "image" else "16:9"
        fallback_res = "2K" if self._media_type == "image" else "720p"

        model_id = str(self.model_combo.currentData() or self.model_combo.currentText() or fallback_model)
        mode = str(self.mode_combo.currentData() or self.mode_combo.currentText() or fallback_mode)
        refs = [self.ref_list.item(i).text() for i in range(self.ref_list.count())] if self.add_ref_btn.isEnabled() else []
        ceiling = self.credit_ceiling_spin.value()
        quality = (
            str(self.quality_combo.currentData() or self.quality_combo.currentText())
            if self.quality_combo.isVisible() and self.quality_combo.count() > 0
            else None
        )
        background = (
            str(self.background_combo.currentData() or self.background_combo.currentText())
            if self.background_combo.isVisible() and self.background_combo.count() > 0
            else None
        )
        settings = GenerationSettings(
            mode=mode,
            ratio=str(self.ratio_combo.currentData() or self.ratio_combo.currentText() or fallback_ratio),
            resolution=str(self.resolution_combo.currentData() or self.resolution_combo.currentText() or fallback_res),
            duration=self.duration_spin.value() if self._media_type == "video" else 0,
            count=self.count_spin.value(),
            quality=quality,
            background=background,
            reference_images=refs,
            credit_ceiling=ceiling if ceiling > 0 else None,
        )
        return model_id, settings

    def _create_project(self) -> None:
        dialog_title = "New Image Project" if self._media_type == "image" else "New Video Project"
        name, ok = QInputDialog.getText(self, dialog_title, "Project name:")
        if not ok or not name.strip():
            return
        safe_slug = "".join(c if c.isalnum() or c in ("-", "_", " ") else "_" for c in name.strip()).strip()
        suggested = self._config.default_output_dir / (safe_slug or "Project")
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Output Folder",
            str(suggested.parent),
        )
        output_dir = Path(folder) if folder else suggested
        proj = self._project_service.create_project(
            name.strip(),
            output_dir,
            media_type=self._media_type,
        )
        self.reload_projects(select_project_id=proj.id)
        if self._on_projects_changed:
            self._on_projects_changed()

    def _rename_project(self) -> None:
        if not self._current_project:
            return
        name, ok = QInputDialog.getText(
            self, "Rename Project", "New project name:", text=self._current_project.name
        )
        if not ok or not name.strip():
            return
        self._project_service.rename_project(self._current_project.id, name.strip())
        self.reload_projects(select_project_id=self._current_project.id)
        if self._on_projects_changed:
            self._on_projects_changed()

    def _delete_project(self) -> None:
        if not self._current_project:
            return
        reply = QMessageBox.question(
            self,
            "Delete Project",
            f"Delete project '{self._current_project.name}' and its local job records?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._project_service.delete_project(self._current_project.id)
        self.reload_projects()
        if self._on_projects_changed:
            self._on_projects_changed()

    def _choose_output_dir(self) -> None:
        if not self._current_project:
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Select Output Folder", self._current_project.output_dir
        )
        if not folder:
            return
        self._project_service.update_output_dir(self._current_project.id, folder)
        self._load_project(self._current_project.id, preserve_selection=True)

    def _open_web_canvas(self) -> None:
        if self._current_project and self._current_project.dreamina_web_url:
            QDesktopServices.openUrl(QUrl(self._current_project.dreamina_web_url))

    def _import_prompts(self) -> None:
        if not self._current_project:
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Prompts",
            "",
            "Prompt Files (*.txt *.csv *.json);;All Files (*.*)",
        )
        if not file_path:
            return
        try:
            items = self._project_service.parse_prompts_file(file_path)
            if not items:
                QMessageBox.information(self, "Import Prompts", "No valid prompts found in file.")
                return
            model_id, settings = self._current_editor_settings()
            added = self._project_service.add_scenes(
                self._current_project.id,
                items,
                default_model=model_id,
                default_settings=settings,
            )
            self._load_project(self._current_project.id)
            if self._on_projects_changed:
                self._on_projects_changed()
            QMessageBox.information(self, "Import Prompts", f"Imported {len(added)} scene(s).")
        except Exception as exc:
            QMessageBox.warning(self, "Import Failed", str(exc))

    def _add_scene(self) -> None:
        if not self._current_project:
            return
        prompt, ok = QInputDialog.getMultiLineText(self, "Add Scene", "Prompt:")
        if not ok or not prompt.strip():
            return
        model_id, settings = self._current_editor_settings()
        added = self._project_service.add_scenes(
            self._current_project.id,
            [PromptImportItem(prompt=prompt.strip())],
            default_model=model_id,
            default_settings=settings,
        )
        self._load_project(self._current_project.id)
        if added:
            self._selected_job_id = added[-1].id
            self._load_project(self._current_project.id, preserve_selection=True)
        if self._on_projects_changed:
            self._on_projects_changed()

    def _delete_selected_scene(self) -> None:
        if self._selected_job_id is None or not self._current_project:
            return
        job = next((j for j in self._scenes if j.id == self._selected_job_id), None)
        if job and job.status in (JobStatus.SUBMITTING, JobStatus.PROCESSING, JobStatus.DOWNLOADING):
            QMessageBox.warning(self, "Cannot Delete", "Cannot delete a scene while it is running.")
            return
        self._project_service._job_repo.delete(self._selected_job_id)  # noqa: SLF001
        self._selected_job_id = None
        self._load_project(self._current_project.id)
        if self._on_projects_changed:
            self._on_projects_changed()

    def _add_reference_image(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Reference Image(s)",
            "",
            "Images (*.png *.jpg *.jpeg *.webp);;All Files (*.*)",
        )
        for p in paths:
            self.ref_list.addItem(p)

    def _save_selected_scene(self) -> bool:
        if self._selected_job_id is None or not self._current_project:
            return False
        prompt = self.prompt_edit.toPlainText().strip()
        if not prompt:
            QMessageBox.warning(self, "Validation", "Prompt cannot be empty.")
            return False
        model_id, settings = self._current_editor_settings()
        try:
            self._project_service.update_scene(
                self._selected_job_id,
                prompt=prompt,
                model=model_id,
                settings=settings,
            )
            self._load_project(self._current_project.id, preserve_selection=True)
            return True
        except Exception as exc:
            QMessageBox.warning(self, "Save Failed", str(exc))
            return False

    def _apply_settings_to_pending(self) -> None:
        if not self._current_project:
            return
        model_id, settings = self._current_editor_settings()
        updated_count = 0
        for job in self._scenes:
            if job.status == JobStatus.PENDING:
                self._project_service.update_scene(job.id, model=model_id, settings=settings)
                updated_count += 1
        self._load_project(self._current_project.id, preserve_selection=True)
        QMessageBox.information(
            self,
            "Applied Settings",
            f"Updated {updated_count} PENDING scene(s) with {model_id} ({settings.mode}, {settings.ratio}, {settings.resolution}, {settings.duration}s).",
        )

    def _start_generation(self) -> None:
        if not self._current_project:
            return
        if self._selected_job_id is not None and not self.prompt_edit.isReadOnly():
            self._save_selected_scene()

        pending = self._project_service.list_scenes(self._current_project.id, status=JobStatus.PENDING)
        if not pending:
            QMessageBox.information(self, "Nothing to Generate", "No PENDING scenes in this project.")
            return
        self._generation_service.start_batch(self._current_project.id)
        if self._on_generation_started:
            self._on_generation_started(self._current_project.id)
