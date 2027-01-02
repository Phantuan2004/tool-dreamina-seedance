"""Screen 2: Project Editor for managing projects, prompts, and Seedance settings."""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
from typing import Callable, Iterator

from PyQt6.QtCore import QSize, Qt, QThread, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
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
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dreamina_controller.adapters.dreamina import DreaminaAdapter, VideoModelSpec
from dreamina_controller.core.config import AppConfig
from dreamina_controller.core.i18n import tr
from dreamina_controller.models import (
    GenerationJob,
    GenerationSettings,
    JobStatus,
    Project,
    compose_reference_images,
)
from dreamina_controller.repositories import AssetRepository, SettingsRepository
from dreamina_controller.services import (
    GenerationService,
    ProjectService,
    PromptImportItem,
    ReferenceAssignmentResult,
    extract_image_prompt,
    infer_video_duration_from_prompt,
)
from dreamina_controller.ui.async_worker import run_in_background
from dreamina_controller.ui.theme import format_prompt_preview, status_color


class AutoMatchReferencesDialog(QDialog):
    """Dialog to assign ordered images (from Image Studio project or folder) by scene number."""

    def __init__(
        self,
        *,
        image_projects: list[Project],
        current_mode: str,
        supports_m2v: bool,
        shared_count: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("automatch.title"))
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        intro = QLabel(tr("automatch.intro"))
        intro.setWordWrap(True)
        intro.setObjectName("MutedLabel")
        layout.addWidget(intro)

        # Source selector
        src_group = QGroupBox(tr("automatch.source_group"))
        src_layout = QVBoxLayout(src_group)
        self.from_project_radio = QRadioButton(tr("automatch.from_project"))
        self.project_combo = QComboBox()
        for proj in image_projects:
            self.project_combo.addItem(f"{proj.name}  ({proj.output_dir})", proj.id)
        if not image_projects:
            self.project_combo.addItem(tr("automatch.no_image_projects"), None)
            self.from_project_radio.setEnabled(False)

        self.from_folder_radio = QRadioButton(tr("automatch.from_folder"))
        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText(tr("automatch.folder_placeholder"))
        self.browse_btn = QPushButton(tr("common.browse"))
        self.browse_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(self.folder_edit, stretch=1)
        folder_row.addWidget(self.browse_btn)

        if image_projects:
            self.from_project_radio.setChecked(True)
        else:
            self.from_folder_radio.setChecked(True)

        self.from_project_radio.toggled.connect(self._sync_enabled)
        src_layout.addWidget(self.from_project_radio)
        src_layout.addWidget(self.project_combo)
        src_layout.addWidget(self.from_folder_radio)
        src_layout.addLayout(folder_row)
        layout.addWidget(src_group)

        # Matching options
        opt_group = QGroupBox(tr("automatch.options_group"))
        opt_layout = QVBoxLayout(opt_group)
        self.match_mode_combo = QComboBox()
        self.match_mode_combo.addItem(tr("automatch.rule_scene_number"), "scene_number")
        self.match_mode_combo.addItem(tr("automatch.rule_sequential"), "sequential")
        opt_layout.addWidget(QLabel(tr("automatch.rule_label")))
        opt_layout.addWidget(self.match_mode_combo)

        self.sync_shared_chk = QCheckBox(tr("automatch.sync_shared", count=shared_count))
        self.sync_shared_chk.setChecked(shared_count > 0)
        opt_layout.addWidget(self.sync_shared_chk)

        self.include_failed_chk = QCheckBox(tr("automatch.include_failed"))
        self.include_failed_chk.setChecked(False)
        opt_layout.addWidget(self.include_failed_chk)

        self.switch_m2v_chk = QCheckBox(tr("automatch.switch_m2v"))
        show_m2v_opt = current_mode == "t2v" and supports_m2v
        self.switch_m2v_chk.setVisible(show_m2v_opt)
        self.switch_m2v_chk.setChecked(show_m2v_opt)
        opt_layout.addWidget(self.switch_m2v_chk)

        layout.addWidget(opt_group)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok_btn:
            ok_btn.setText(tr("common.ok"))
        if cancel_btn:
            cancel_btn.setText(tr("common.cancel"))
        buttons.accepted.connect(self._accept_validated)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._sync_enabled()

    def _sync_enabled(self) -> None:
        use_proj = self.from_project_radio.isChecked() and self.from_project_radio.isEnabled()
        self.project_combo.setEnabled(use_proj)
        self.folder_edit.setEnabled(not use_proj)
        self.browse_btn.setEnabled(not use_proj)

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("automatch.select_folder_title"))
        if folder:
            self.folder_edit.setText(folder)

    def _accept_validated(self) -> None:
        if self.from_project_radio.isChecked():
            if self.project_combo.currentData() is None:
                QMessageBox.warning(self, tr("automatch.missing_source"), tr("automatch.missing_project_msg"))
                return
        else:
            if not self.folder_edit.text().strip():
                QMessageBox.warning(self, tr("automatch.missing_folder_title"), tr("automatch.missing_folder_msg"))
                return
        self.accept()

    @property
    def source_image_project_id(self) -> int | None:
        if self.from_project_radio.isChecked():
            val = self.project_combo.currentData()
            return int(val) if val is not None else None
        return None

    @property
    def source_folder(self) -> str | None:
        if self.from_folder_radio.isChecked():
            return self.folder_edit.text().strip() or None
        return None

    @property
    def match_mode(self) -> str:
        return str(self.match_mode_combo.currentData() or "scene_number")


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
        settings_repo: SettingsRepository | None = None,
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
        self._settings_repo = settings_repo
        self._media_type = media_type if media_type in ("video", "image") else "video"
        self._on_generation_started = on_generation_started
        self._on_projects_changed = on_projects_changed

        self._workers: list[QThread] = []
        self._models_by_id: dict[str, VideoModelSpec] = {}
        self._account_tier: str | None = None
        self._logged_in_state: bool | None = None
        self._cap_state: tuple[str, dict] = ("loading_default", {})
        self._current_project: Project | None = None
        self._scenes: list[GenerationJob] = []
        self._selected_job_id: int | None = None
        self._populating_controls = False
        self._sync_suppress_depth = 0
        self._loaded_config_project_id: int | None = None
        self._has_quality = False
        self._has_background = False
        self._has_explicit_mode = False

        self._build_ui()
        self.retranslate_ui()
        self._load_studio_preset_into_controls()
        self.reload_projects()

    @contextmanager
    def _suppress_batch_sync(self) -> Iterator[None]:
        self._sync_suppress_depth += 1
        self._populating_controls = True
        try:
            yield
        finally:
            self._sync_suppress_depth = max(0, self._sync_suppress_depth - 1)
            self._populating_controls = self._sync_suppress_depth > 0

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        # Header + Project Controls
        top_bar = QHBoxLayout()
        self.title_lbl = QLabel()
        self.title_lbl.setObjectName("PageTitle")
        top_bar.addWidget(self.title_lbl)

        self.tier_badge_lbl = QLabel()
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

        self.new_proj_btn = QPushButton()
        self.new_proj_btn.clicked.connect(self._create_project)
        self.rename_proj_btn = QPushButton()
        self.rename_proj_btn.clicked.connect(self._rename_project)
        self.delete_proj_btn = QPushButton()
        self.delete_proj_btn.setObjectName("DangerButton")
        self.delete_proj_btn.clicked.connect(self._delete_project)
        self.open_canvas_btn = QPushButton()
        self.open_canvas_btn.clicked.connect(self._open_web_canvas)

        for btn in (self.new_proj_btn, self.rename_proj_btn, self.delete_proj_btn, self.open_canvas_btn):
            top_bar.addWidget(btn)
        root.addLayout(top_bar)

        # Output Directory Bar
        dir_card = QFrame()
        dir_card.setObjectName("Card")
        dir_layout = QHBoxLayout(dir_card)
        dir_layout.setContentsMargins(12, 8, 12, 8)
        self.output_folder_lbl = QLabel()
        dir_layout.addWidget(self.output_folder_lbl)
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setReadOnly(True)
        dir_layout.addWidget(self.output_dir_edit, stretch=1)
        self.browse_dir_btn = QPushButton()
        self.browse_dir_btn.clicked.connect(self._choose_output_dir)
        dir_layout.addWidget(self.browse_dir_btn)
        self.refresh_models_btn = QPushButton()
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
        self.import_btn = QPushButton()
        self.import_btn.clicked.connect(self._import_prompts)
        self.add_scene_btn = QPushButton()
        self.add_scene_btn.clicked.connect(self._add_scene)
        self.del_scene_btn = QPushButton()
        self.del_scene_btn.clicked.connect(self._delete_selected_scene)
        prompt_bar.addWidget(self.import_btn)
        prompt_bar.addWidget(self.add_scene_btn)
        prompt_bar.addWidget(self.del_scene_btn)
        prompt_bar.addStretch()
        left_layout.addLayout(prompt_bar)

        self.scene_table = QTableWidget(0, 7)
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
        right_panel.setMinimumWidth(360)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(12, 12, 12, 12)
        right_layout.setSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll_body = QWidget()
        body_layout = QVBoxLayout(scroll_body)
        body_layout.setContentsMargins(2, 2, 6, 2)
        body_layout.setSpacing(10)

        self.editor_title_lbl = QLabel()
        self.editor_title_lbl.setObjectName("SectionTitle")
        body_layout.addWidget(self.editor_title_lbl)

        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setMaximumHeight(96)
        self.prompt_lbl = QLabel()
        body_layout.addWidget(self.prompt_lbl)
        body_layout.addWidget(self.prompt_edit)

        self.cfg_group = QGroupBox()
        self._cfg_form = QFormLayout(self.cfg_group)
        form = self._cfg_form
        form.setSpacing(8)

        self.model_combo = QComboBox()
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        self.mode_combo = QComboBox()
        self.mode_combo.activated.connect(self._mark_explicit_mode)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.ratio_combo = QComboBox()
        self.ratio_combo.currentIndexChanged.connect(self._on_batch_setting_changed)
        self.resolution_combo = QComboBox()
        self.resolution_combo.currentIndexChanged.connect(self._on_batch_setting_changed)

        self.model_row_lbl = QLabel()
        self.mode_row_lbl = QLabel()
        self.ratio_row_lbl = QLabel()
        self.resolution_row_lbl = QLabel()
        self.quality_label = QLabel()
        self.quality_combo = QComboBox()
        self.quality_combo.currentIndexChanged.connect(self._on_batch_setting_changed)
        self.background_label = QLabel()
        self.background_combo = QComboBox()
        self.background_combo.currentIndexChanged.connect(self._on_batch_setting_changed)

        self.duration_label = QLabel()
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(4, 30)
        self.duration_spin.setValue(5)
        self.duration_spin.valueChanged.connect(self._on_duration_changed)

        self.count_label = QLabel()
        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 8)
        self.count_spin.setValue(1)
        self.count_spin.valueChanged.connect(self._on_batch_setting_changed)

        self.credit_ceiling_lbl = QLabel()
        self.credit_ceiling_spin = QSpinBox()
        self.credit_ceiling_spin.setRange(0, 100000)
        self.credit_ceiling_spin.setValue(0)
        self.credit_ceiling_spin.valueChanged.connect(self._on_batch_setting_changed)

        form.addRow(self.model_row_lbl, self.model_combo)
        form.addRow(self.mode_row_lbl, self.mode_combo)
        form.addRow(self.ratio_row_lbl, self.ratio_combo)
        form.addRow(self.resolution_row_lbl, self.resolution_combo)
        form.addRow(self.quality_label, self.quality_combo)
        form.addRow(self.background_label, self.background_combo)
        form.addRow(self.duration_label, self.duration_spin)
        form.addRow(self.count_label, self.count_spin)
        form.addRow(self.credit_ceiling_lbl, self.credit_ceiling_spin)
        body_layout.addWidget(self.cfg_group)

        self.auto_sync_chk = QCheckBox()
        self.auto_sync_chk.setChecked(True)
        body_layout.addWidget(self.auto_sync_chk)

        self.auto_duration_chk = QCheckBox()
        self.auto_duration_chk.setChecked(True)
        self.auto_duration_chk.toggled.connect(self._on_auto_duration_toggled)
        body_layout.addWidget(self.auto_duration_chk)

        is_video = self._media_type == "video"
        self.duration_label.setVisible(is_video)
        self.duration_spin.setVisible(is_video)
        self.auto_duration_chk.setVisible(is_video)
        self.quality_label.setVisible(False)
        self.quality_combo.setVisible(False)
        self.background_label.setVisible(False)
        self.background_combo.setVisible(False)

        self.cap_status_lbl = QLabel()
        self.cap_status_lbl.setObjectName("MutedLabel")
        self.cap_status_lbl.setWordWrap(True)
        body_layout.addWidget(self.cap_status_lbl)

        # Layered Reference Images Box: Shared (Characters/Bg) + Per-Scene (Ordered)
        self.ref_group = QGroupBox()
        ref_layout = QVBoxLayout(self.ref_group)
        ref_layout.setSpacing(6)
        self.ref_hint_lbl = QLabel("")
        self.ref_hint_lbl.setObjectName("MutedLabel")
        self.ref_hint_lbl.setWordWrap(True)
        ref_layout.addWidget(self.ref_hint_lbl)

        self.shared_hdr_lbl = QLabel()
        self.shared_hdr_lbl.setStyleSheet("font-size: 11px; color: #C7CDD6;")
        ref_layout.addWidget(self.shared_hdr_lbl)
        self.shared_ref_list = QListWidget()
        self._configure_ref_thumbnail_list(self.shared_ref_list)
        ref_layout.addWidget(self.shared_ref_list)

        shared_btns = QHBoxLayout()
        self.add_shared_ref_btn = QPushButton()
        self.add_shared_ref_btn.clicked.connect(self._add_shared_reference_image)
        self.clear_shared_ref_btn = QPushButton()
        self.clear_shared_ref_btn.clicked.connect(self._clear_shared_reference_images)
        shared_btns.addWidget(self.add_shared_ref_btn)
        shared_btns.addWidget(self.clear_shared_ref_btn)
        ref_layout.addLayout(shared_btns)

        self.scene_hdr_lbl = QLabel()
        self.scene_hdr_lbl.setStyleSheet("font-size: 11px; color: #C7CDD6; margin-top: 4px;")
        ref_layout.addWidget(self.scene_hdr_lbl)
        self.ref_list = QListWidget()
        self._configure_ref_thumbnail_list(self.ref_list)
        ref_layout.addWidget(self.ref_list)

        ref_btns = QHBoxLayout()
        self.add_ref_btn = QPushButton()
        self.add_ref_btn.clicked.connect(self._add_reference_image)
        self.clear_ref_btn = QPushButton()
        self.clear_ref_btn.clicked.connect(self.ref_list.clear)
        ref_btns.addWidget(self.add_ref_btn)
        ref_btns.addWidget(self.clear_ref_btn)
        ref_layout.addLayout(ref_btns)

        self.auto_match_btn = QPushButton()
        self.auto_match_btn.clicked.connect(self._open_auto_match_dialog)
        ref_layout.addWidget(self.auto_match_btn)

        self.scene_ref_first_chk = QCheckBox()
        self.scene_ref_first_chk.toggled.connect(self._on_batch_setting_changed)
        ref_layout.addWidget(self.scene_ref_first_chk)
        body_layout.addWidget(self.ref_group)
        body_layout.addStretch()

        scroll.setWidget(scroll_body)
        right_layout.addWidget(scroll, stretch=1)

        edit_btns = QHBoxLayout()
        self.save_scene_btn = QPushButton()
        self.save_scene_btn.clicked.connect(self._save_selected_scene)
        self.apply_all_btn = QPushButton()
        self.apply_all_btn.clicked.connect(self._apply_settings_to_pending)
        self.regen_scene_btn = QPushButton()
        self.regen_scene_btn.setEnabled(False)
        self.regen_scene_btn.clicked.connect(self._regenerate_selected_scene)
        edit_btns.addWidget(self.save_scene_btn)
        edit_btns.addWidget(self.apply_all_btn)
        edit_btns.addWidget(self.regen_scene_btn)
        right_layout.addLayout(edit_btns)

        self.start_gen_btn = QPushButton()
        self.start_gen_btn.setObjectName("PrimaryButton")
        self.start_gen_btn.setMinimumHeight(38)
        self.start_gen_btn.clicked.connect(self._start_generation)
        right_layout.addWidget(self.start_gen_btn)

        splitter.addWidget(right_panel)
        splitter.setSizes([640, 380])
        root.addWidget(splitter, stretch=1)

    def retranslate_ui(self) -> None:
        self.title_lbl.setText(
            tr("studio.image.title") if self._media_type == "image" else tr("studio.video.title")
        )
        if self._logged_in_state is None:
            self.tier_badge_lbl.setText(tr("studio.tier.checking"))
        else:
            self.set_account_tier(self._account_tier, logged_in=self._logged_in_state)

        self.new_proj_btn.setText(tr("studio.new_project"))
        self.rename_proj_btn.setText(tr("studio.rename"))
        self.delete_proj_btn.setText(tr("studio.delete"))
        self.open_canvas_btn.setText(tr("studio.open_canvas_web"))
        self.output_folder_lbl.setText(tr("studio.output_folder"))
        self.browse_dir_btn.setText(tr("studio.choose_folder"))
        self.refresh_models_btn.setText(tr("studio.refresh_models"))
        self.import_btn.setText(tr("studio.import_prompts"))
        self.add_scene_btn.setText(tr("studio.add_scene"))
        self.del_scene_btn.setText(tr("studio.remove_scene"))

        self.scene_table.setHorizontalHeaderLabels(
            [
                tr("studio.table.scene"),
                tr("studio.table.prompt"),
                tr("studio.table.model"),
                tr("studio.table.settings"),
                tr("studio.table.status"),
                tr("studio.table.task_id"),
                tr("studio.table.output_file"),
            ]
        )

        self.prompt_lbl.setText(tr("studio.prompt_label"))
        self.prompt_edit.setPlaceholderText(
            tr("studio.prompt_hint.image") if self._media_type == "image" else tr("studio.prompt_hint.video")
        )
        self.cfg_group.setTitle(
            tr("studio.cfg.image") if self._media_type == "image" else tr("studio.cfg.video")
        )
        self.model_row_lbl.setText(tr("studio.model_label"))
        self.mode_row_lbl.setText(tr("studio.mode_label"))
        self.ratio_row_lbl.setText(tr("studio.ratio_label"))
        self.resolution_row_lbl.setText(tr("studio.resolution_label"))
        self.quality_label.setText(tr("studio.quality_label"))
        self.background_label.setText(tr("studio.background_label"))
        self.duration_label.setText(tr("studio.duration_label"))
        self.duration_spin.setSuffix(tr("studio.duration_suffix"))
        self.count_label.setText(tr("studio.count_label"))
        self.credit_ceiling_lbl.setText(tr("studio.credit_ceiling_label"))
        self.credit_ceiling_spin.setSpecialValueText(tr("studio.credit_auto"))
        self.auto_sync_chk.setText(tr("studio.apply_all_pending_chk"))
        self.auto_sync_chk.setToolTip(tr("studio.apply_all_pending_tip"))
        self.auto_duration_chk.setText(tr("studio.auto_duration_chk"))
        self.auto_duration_chk.setToolTip(tr("studio.auto_duration_tip"))

        self._render_cap_status()

        self.ref_group.setTitle(tr("studio.refs_group"))
        self.shared_hdr_lbl.setText(tr("studio.shared_refs_hdr"))
        self.add_shared_ref_btn.setText(tr("studio.add_shared"))
        self.clear_shared_ref_btn.setText(tr("studio.clear_shared"))
        self.scene_hdr_lbl.setText(tr("studio.scene_refs_hdr"))
        self.add_ref_btn.setText(tr("studio.add_scene_img"))
        self.clear_ref_btn.setText(tr("studio.clear_scene"))
        self.auto_match_btn.setText(tr("studio.auto_match"))
        self.scene_ref_first_chk.setText(tr("studio.scene_ref_first"))
        self.scene_ref_first_chk.setToolTip(tr("studio.scene_ref_first_tip"))
        self.save_scene_btn.setText(tr("studio.save_scene"))
        self.apply_all_btn.setText(tr("studio.apply_pending"))
        self.regen_scene_btn.setText(tr("studio.regenerate_scene"))
        self.start_gen_btn.setText(tr("studio.start_batch"))

        selected_job = next((j for j in self._scenes if j.id == self._selected_job_id), None)
        if selected_job is not None:
            self.editor_title_lbl.setText(
                tr("studio.editor_scene_title", scene=selected_job.scene_number, status=selected_job.status.value)
            )
            with self._suppress_batch_sync():
                cur_model, cur_settings = self._batch_template_settings()
                self._populate_mode_constraints(cur_model, cur_settings.mode, cur_settings)
        else:
            self.editor_title_lbl.setText(tr("studio.editor_title"))
            with self._suppress_batch_sync():
                self._on_mode_changed()

    def _render_cap_status(self) -> None:
        state_key, kwargs = self._cap_state
        media_label = tr("studio.media.image") if self._media_type == "image" else tr("studio.media.video")
        if state_key == "loading_default":
            self.cap_status_lbl.setText(tr("studio.cap.loading_default"))
        elif state_key == "loading":
            self.cap_status_lbl.setText(tr("studio.cap.loading", media=media_label))
        elif state_key == "loaded":
            self.cap_status_lbl.setText(tr("studio.cap.loaded", count=kwargs["count"], media=media_label))
        elif state_key == "none":
            self.cap_status_lbl.setText(tr("studio.cap.none", media=media_label))
        elif state_key == "unavailable":
            self.cap_status_lbl.setText(tr("studio.cap.unavailable", err=kwargs["err"]))

    def set_account_tier(self, tier_text: str | None, *, logged_in: bool = True) -> None:
        """Display the active Dreamina account plan/tier (e.g. ULTRA, MAESTRO, PRO)."""
        self._account_tier = tier_text
        self._logged_in_state = logged_in
        if not logged_in:
            self.tier_badge_lbl.setText(tr("studio.tier.not_signed_in"))
            self.tier_badge_lbl.setStyleSheet(
                "background-color: #23272F; color: #D29922; border: 1px solid #353B47; "
                "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600;"
            )
            return
        label = (tier_text or "Standard").upper()
        self.tier_badge_lbl.setText(tr("studio.tier.plan", tier=label))
        self.tier_badge_lbl.setStyleSheet(
            "background-color: #23272F; color: #56D364; border: 1px solid #353B47; "
            "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600;"
        )

    def load_capabilities_async(self, *, refresh: bool = False) -> None:
        self._cap_state = ("loading", {})
        self._render_cap_status()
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
                self._cap_state = ("loaded", {"count": len(models)})
            else:
                self._cap_state = ("none", {})
            self._render_cap_status()

        def _fail(err: str) -> None:
            self.refresh_models_btn.setEnabled(True)
            self._cap_state = ("unavailable", {"err": err})
            self._render_cap_status()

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
            self._loaded_config_project_id = None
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
        switched_project = self._loaded_config_project_id != proj.id
        self._loaded_config_project_id = proj.id

        self.scene_table.blockSignals(True)
        self.scene_table.setRowCount(len(self._scenes))
        row_to_select = 0 if self._scenes else -1
        for row, job in enumerate(self._scenes):
            asset = self._asset_repo.get_by_job_id(job.id)
            out_name = Path(asset.file_path).name if asset and asset.verified else "-"
            cfg_summary, cfg_tooltip = self._format_scene_summary(job)

            prompt_item = QTableWidgetItem(format_prompt_preview(job.prompt))
            prompt_item.setToolTip(job.prompt)
            cfg_item = QTableWidgetItem(cfg_summary)
            if cfg_tooltip:
                cfg_item.setToolTip(cfg_tooltip)
            items = [
                QTableWidgetItem(f"{job.scene_number:03d}"),
                prompt_item,
                QTableWidgetItem(job.model),
                cfg_item,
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

        if switched_project:
            seed_job = next((j for j in self._scenes if j.status == JobStatus.PENDING), None)
            if seed_job is None and self._scenes:
                seed_job = self._scenes[0]
            if seed_job is not None:
                self._apply_settings_to_controls(seed_job.model, seed_job.settings)
            else:
                self._has_explicit_mode = False
                if not self._load_studio_preset_into_controls():
                    self._apply_max_ref_default_mode()

        if row_to_select >= 0:
            self.scene_table.selectRow(row_to_select)
            self._populate_editor_for_job(self._scenes[row_to_select], load_batch_config=switched_project)
        else:
            self._selected_job_id = None
            self.editor_title_lbl.setText(tr("studio.editor_title"))
            self.prompt_edit.clear()
            self.ref_list.clear()

    def _format_scene_summary(self, job: GenerationJob) -> tuple[str, str]:
        s = job.settings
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

        effective_refs = s.effective_reference_images()
        if effective_refs:
            if s.shared_reference_images or s.scene_reference_images:
                cfg_summary = (
                    f"{cfg_summary} | refs:{len(s.shared_reference_images)}+"
                    f"{len(s.scene_reference_images)}"
                )
            else:
                cfg_summary = f"{cfg_summary} | refs:{len(effective_refs)}"
        cfg_tooltip = self._format_refs_tooltip(s) if effective_refs else ""
        return cfg_summary, cfg_tooltip

    def _update_project_buttons_state(self) -> None:
        has_proj = self._current_project is not None
        self.rename_proj_btn.setEnabled(has_proj)
        self.delete_proj_btn.setEnabled(has_proj)
        self.browse_dir_btn.setEnabled(has_proj)
        self.import_btn.setEnabled(has_proj)
        self.add_scene_btn.setEnabled(has_proj)
        self.del_scene_btn.setEnabled(has_proj)
        self.start_gen_btn.setEnabled(has_proj)
        self.auto_match_btn.setEnabled(has_proj)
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
            self._populate_editor_for_job(
                self._scenes[row],
                load_batch_config=not self.auto_sync_chk.isChecked(),
            )

    def _mark_explicit_mode(self) -> None:
        self._has_explicit_mode = True

    def _preferred_default_mode(self, model_id: str) -> str:
        spec = self._models_by_id.get(model_id)
        if spec:
            best = spec.max_image_reference_mode()
            if best:
                return best
        return "i2i" if self._media_type == "image" else "m2v"

    def _apply_max_ref_default_mode(self) -> None:
        model_id = str(self.model_combo.currentData() or self.model_combo.currentText() or "")
        preferred = self._preferred_default_mode(model_id)
        with self._suppress_batch_sync():
            self._populate_mode_combo(model_id, preferred)
            chosen_mode = str(self.mode_combo.currentData() or self.mode_combo.currentText() or preferred)
            self._populate_mode_constraints(model_id, chosen_mode, None)

    def _apply_settings_to_controls(self, model_id: str, settings: GenerationSettings) -> None:
        self._has_explicit_mode = True
        with self._suppress_batch_sync():
            self._select_or_insert_combo(self.model_combo, model_id)
            self._populate_mode_combo(model_id, settings.mode)
            self._populate_mode_constraints(model_id, settings.mode, settings)
            self.credit_ceiling_spin.setValue(settings.credit_ceiling or 0)
            self.shared_ref_list.clear()
            for ref in settings.shared_reference_images:
                self._append_ref_item(self.shared_ref_list, ref)
            self.scene_ref_first_chk.setChecked(bool(settings.scene_ref_first))

    def _populate_editor_for_job(
        self,
        job: GenerationJob,
        *,
        load_batch_config: bool = True,
    ) -> None:
        self._selected_job_id = job.id
        self.editor_title_lbl.setText(
            tr("studio.editor_scene_title", scene=job.scene_number, status=job.status.value)
        )
        self.prompt_edit.setPlainText(job.prompt)

        settings = job.settings
        if load_batch_config:
            self._apply_settings_to_controls(job.model, settings)

        with self._suppress_batch_sync():
            if self._media_type == "video" and settings.duration > 0:
                min_d = self.duration_spin.minimum()
                max_d = self.duration_spin.maximum()
                self.duration_spin.setValue(max(min_d, min(max_d, settings.duration)))
            self.ref_list.clear()
            scene_refs = (
                settings.scene_reference_images
                if (settings.shared_reference_images or settings.scene_reference_images)
                else settings.reference_images
            )
            for ref in scene_refs:
                self._append_ref_item(self.ref_list, ref)

        editable = job.status in (JobStatus.PENDING, JobStatus.FAILED, JobStatus.UNKNOWN, JobStatus.CANCELLED)
        self.prompt_edit.setReadOnly(not editable)
        self.save_scene_btn.setEnabled(editable)
        self.regen_scene_btn.setEnabled(
            job.status in (JobStatus.FAILED, JobStatus.UNKNOWN, JobStatus.CANCELLED)
        )

    def _populate_model_combo(self) -> None:
        current_model = self.model_combo.currentData() or self.model_combo.currentText()
        current_mode = str(self.mode_combo.currentData() or self.mode_combo.currentText() or "")
        with self._suppress_batch_sync():
            self.model_combo.clear()
            for model_id, spec in self._models_by_id.items():
                self.model_combo.addItem(f"{spec.display_name} ({model_id})", model_id)
            if current_model:
                self._select_or_insert_combo(self.model_combo, str(current_model))
            elif self.model_combo.count() > 0:
                self.model_combo.setCurrentIndex(0)
            chosen_model = str(self.model_combo.currentData() or self.model_combo.currentText())
            preferred_mode = (
                current_mode
                if (self._has_explicit_mode and current_mode)
                else self._preferred_default_mode(chosen_model)
            )
            self._populate_mode_combo(chosen_model, preferred_mode)
            chosen_mode = str(
                self.mode_combo.currentData() or self.mode_combo.currentText() or preferred_mode
            )
            self._populate_mode_constraints(chosen_model, chosen_mode, None)

    def _on_model_changed(self) -> None:
        if self._populating_controls:
            return
        model_id = str(self.model_combo.currentData() or self.model_combo.currentText())
        current_mode = str(self.mode_combo.currentData() or self.mode_combo.currentText() or "")
        preferred_mode = (
            current_mode
            if (self._has_explicit_mode and current_mode)
            else self._preferred_default_mode(model_id)
        )
        with self._suppress_batch_sync():
            self._populate_mode_combo(model_id, preferred_mode)
            chosen_mode = str(
                self.mode_combo.currentData() or self.mode_combo.currentText() or preferred_mode
            )
            self._populate_mode_constraints(model_id, chosen_mode, None)
        self._on_batch_setting_changed()

    def _populate_mode_combo(self, model_id: str, preferred_mode: str) -> None:
        spec = self._models_by_id.get(model_id)
        self.mode_combo.blockSignals(True)
        self.mode_combo.clear()
        if spec:
            for mode_name in spec.mode_names:
                self.mode_combo.addItem(mode_name, mode_name)
            if preferred_mode in spec.mode_names:
                self._select_or_insert_combo(self.mode_combo, preferred_mode)
            else:
                self._select_or_insert_combo(self.mode_combo, self._preferred_default_mode(model_id))
        else:
            fallbacks = ("i2i", "t2i") if self._media_type == "image" else ("m2v", "first_last_frame", "t2v")
            for fallback in fallbacks:
                self.mode_combo.addItem(fallback, fallback)
            self._select_or_insert_combo(self.mode_combo, preferred_mode or fallbacks[0])
        self.mode_combo.blockSignals(False)

    def _on_mode_changed(self) -> None:
        if self._populating_controls:
            return
        model_id = str(self.model_combo.currentData() or self.model_combo.currentText())
        mode_name = str(
            self.mode_combo.currentData()
            or self.mode_combo.currentText()
            or self._preferred_default_mode(model_id)
        )
        with self._suppress_batch_sync():
            self._populate_mode_constraints(model_id, mode_name, None)
        self._on_batch_setting_changed()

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

        with self._suppress_batch_sync():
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
            self._has_quality = has_quality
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
            self._has_background = has_bg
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
            default=(0 if mode_name in ("t2v", "t2i") else 9),
        )
        min_refs = min(
            (m.references.min_total for m in mode_specs),
            default=0,
        )
        refs_allowed = max_refs > 0
        self.add_shared_ref_btn.setEnabled(refs_allowed)
        self.clear_shared_ref_btn.setEnabled(refs_allowed)
        self.add_ref_btn.setEnabled(refs_allowed)
        self.clear_ref_btn.setEnabled(refs_allowed)
        self.scene_ref_first_chk.setEnabled(refs_allowed)
        self.auto_match_btn.setEnabled(self._current_project is not None)
        if not refs_allowed:
            alt = "i2i" if self._media_type == "image" else "first_last_frame / m2v"
            self.ref_hint_lbl.setText(tr("studio.refs_unsupported", mode=mode_name, alt=alt))
        elif min_refs > 0:
            self.ref_hint_lbl.setText(
                tr("studio.refs_supported_min", mode=mode_name, min_refs=min_refs, max_refs=max_refs)
            )
        else:
            self.ref_hint_lbl.setText(tr("studio.refs_supported", mode=mode_name, max_refs=max_refs))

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

    @staticmethod
    def _configure_ref_thumbnail_list(list_widget: QListWidget) -> None:
        list_widget.setViewMode(QListWidget.ViewMode.IconMode)
        list_widget.setIconSize(QSize(56, 56))
        list_widget.setGridSize(QSize(78, 84))
        list_widget.setResizeMode(QListWidget.ResizeMode.Adjust)
        list_widget.setMovement(QListWidget.Movement.Static)
        list_widget.setWordWrap(True)
        list_widget.setMinimumHeight(96)
        list_widget.setMaximumHeight(124)

    @staticmethod
    def _append_ref_item(list_widget: QListWidget, file_path: str) -> None:
        cleaned = str(file_path).strip()
        if not cleaned:
            return
        name = Path(cleaned).name or cleaned
        item = QListWidgetItem(name)
        p = Path(cleaned)
        if p.is_file():
            pix = QPixmap(str(p))
            if not pix.isNull():
                scaled = pix.scaled(
                    56,
                    56,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                item.setIcon(QIcon(scaled))
        item.setData(Qt.ItemDataRole.UserRole, cleaned)
        item.setToolTip(cleaned)
        list_widget.addItem(item)

    @staticmethod
    def _list_ref_paths(list_widget: QListWidget) -> list[str]:
        paths: list[str] = []
        for i in range(list_widget.count()):
            item = list_widget.item(i)
            if item is None:
                continue
            val = str(item.data(Qt.ItemDataRole.UserRole) or item.text()).strip()
            if val:
                paths.append(val)
        return paths

    @staticmethod
    def _format_refs_tooltip(settings: GenerationSettings) -> str:
        lines: list[str] = []
        shared_set = set(settings.shared_reference_images)
        scene_set = set(settings.scene_reference_images)
        for idx, path_str in enumerate(settings.effective_reference_images(), start=1):
            tags: list[str] = []
            if path_str in shared_set:
                tags.append(tr("studio.ref_tag.shared"))
            if path_str in scene_set:
                tags.append(tr("studio.ref_tag.scene"))
            prefix = f"[{'/'.join(tags)}] " if tags else ""
            lines.append(f"{idx}. {prefix}{path_str}")
        return "\n".join(lines)

    def _current_max_refs(self, model_id: str | None = None, mode_name: str | None = None) -> int | None:
        mid = model_id or str(self.model_combo.currentData() or self.model_combo.currentText() or "")
        mode = mode_name or str(self.mode_combo.currentData() or self.mode_combo.currentText() or "")
        spec = self._models_by_id.get(mid)
        if not spec:
            return None
        mode_specs = spec.matching_modes(mode)
        if not mode_specs:
            return None
        return max(m.references.max_total for m in mode_specs)

    def _preset_storage_key(self) -> str:
        return f"studio_defaults_{self._media_type}"

    def _save_studio_preset(self, model_id: str, settings: GenerationSettings) -> None:
        if self._settings_repo is None:
            return
        payload = {
            "model": model_id,
            "mode": settings.mode,
            "ratio": settings.ratio,
            "resolution": settings.resolution,
            "duration": settings.duration,
            "count": settings.count,
            "quality": settings.quality,
            "background": settings.background,
            "shared_reference_images": list(settings.shared_reference_images),
            "scene_ref_first": settings.scene_ref_first,
            "credit_ceiling": None,
        }
        self._settings_repo.set(self._preset_storage_key(), json.dumps(payload, ensure_ascii=False))

    def _load_studio_preset_into_controls(self) -> bool:
        if self._settings_repo is None:
            return False
        raw = self._settings_repo.get(self._preset_storage_key())
        if not raw:
            return False
        try:
            data = json.loads(raw)
            model_id = str(data.get("model") or "")
            if not model_id:
                return False
            settings = GenerationSettings.from_json(data)
            settings.credit_ceiling = None
        except Exception:
            return False
        self._apply_settings_to_controls(model_id, settings)
        return True

    def _batch_template_settings(self) -> tuple[str, GenerationSettings]:
        """Return studio batch configuration + shared references (never includes per-scene images)."""
        model_id, settings = self._current_editor_settings()
        batch_settings = GenerationSettings(
            mode=settings.mode,
            ratio=settings.ratio,
            resolution=settings.resolution,
            duration=settings.duration,
            count=settings.count,
            quality=settings.quality,
            background=settings.background,
            reference_images=list(settings.shared_reference_images),
            shared_reference_images=list(settings.shared_reference_images),
            scene_reference_images=[],
            scene_ref_first=settings.scene_ref_first,
            credit_ceiling=settings.credit_ceiling,
        )
        return model_id, batch_settings

    def _update_scene_table_row_summaries(self) -> None:
        if self._current_project is None:
            return
        self._scenes = self._project_service.list_scenes(self._current_project.id)
        by_id = {j.id: j for j in self._scenes}
        for row in range(self.scene_table.rowCount()):
            item0 = self.scene_table.item(row, 0)
            if item0 is None:
                continue
            job_id = item0.data(Qt.ItemDataRole.UserRole)
            job = by_id.get(job_id)
            if job is None:
                continue
            cfg_summary, cfg_tooltip = self._format_scene_summary(job)
            model_item = self.scene_table.item(row, 2)
            cfg_item = self.scene_table.item(row, 3)
            if model_item is not None:
                model_item.setText(job.model)
            if cfg_item is not None:
                cfg_item.setText(cfg_summary)
                cfg_item.setToolTip(cfg_tooltip)

    def _use_per_scene_duration(self) -> bool:
        return self._media_type == "video" and self.auto_duration_chk.isChecked()

    def _on_duration_changed(self, value: int) -> None:
        if self._populating_controls or self._sync_suppress_depth > 0:
            return
        if not self._use_per_scene_duration():
            self._on_batch_setting_changed()
            return
        # Update preset fallback duration, and apply manual duration change ONLY to selected scene.
        model_id, batch_settings = self._batch_template_settings()
        self._save_studio_preset(model_id, batch_settings)
        if self._selected_job_id is not None and self._current_project is not None:
            job = self._project_service.get_scene(self._selected_job_id)
            if job is not None and job.status in (JobStatus.PENDING, JobStatus.FAILED, JobStatus.CANCELLED):
                s = job.settings
                s.duration = int(value)
                self._project_service.update_scene(job.id, settings=s)
                self._update_scene_table_row_summaries()

    def _on_auto_duration_toggled(self, checked: bool) -> None:
        if self._populating_controls or self._sync_suppress_depth > 0:
            return
        if checked and self._current_project is not None:
            model_id, batch_settings = self._batch_template_settings()
            self._project_service.apply_settings_to_pending(
                self._current_project.id,
                model=model_id,
                template_settings=batch_settings,
                preserve_per_scene_duration=True,
                auto_duration_from_prompt=True,
            )
            self._update_scene_table_row_summaries()
            if self._selected_job_id is not None:
                selected = next((j for j in self._scenes if j.id == self._selected_job_id), None)
                if selected is not None:
                    with self._suppress_batch_sync():
                        self.duration_spin.setValue(
                            max(self.duration_spin.minimum(), min(self.duration_spin.maximum(), selected.settings.duration))
                        )

    def _on_batch_setting_changed(self, *_args) -> None:
        if self._populating_controls or self._sync_suppress_depth > 0:
            return
        model_id, batch_settings = self._batch_template_settings()
        self._save_studio_preset(model_id, batch_settings)
        if self._current_project is not None and self.auto_sync_chk.isChecked():
            per_scene_dur = self._use_per_scene_duration()
            self._project_service.apply_settings_to_pending(
                self._current_project.id,
                model=model_id,
                template_settings=batch_settings,
                preserve_per_scene_duration=per_scene_dur,
                auto_duration_from_prompt=per_scene_dur,
            )
            self._update_scene_table_row_summaries()

    def _current_editor_settings(self) -> tuple[str, GenerationSettings]:
        fallback_model = "seedream_5.5" if self._media_type == "image" else "seedance_2.0_fast"
        fallback_mode = "i2i" if self._media_type == "image" else "m2v"
        fallback_ratio = "1:1" if self._media_type == "image" else "16:9"
        fallback_res = "2K" if self._media_type == "image" else "720p"

        model_id = str(self.model_combo.currentData() or self.model_combo.currentText() or fallback_model)
        mode = str(self.mode_combo.currentData() or self.mode_combo.currentText() or fallback_mode)
        refs_allowed = self.add_ref_btn.isEnabled()
        shared_refs = self._list_ref_paths(self.shared_ref_list) if refs_allowed else []
        scene_refs = self._list_ref_paths(self.ref_list) if refs_allowed else []
        scene_first = self.scene_ref_first_chk.isChecked() if refs_allowed else False
        combined_refs = compose_reference_images(
            shared_refs,
            scene_refs,
            scene_ref_first=scene_first,
        )
        ceiling = self.credit_ceiling_spin.value()
        quality = (
            str(self.quality_combo.currentData() or self.quality_combo.currentText())
            if self._has_quality and self.quality_combo.count() > 0
            else None
        )
        background = (
            str(self.background_combo.currentData() or self.background_combo.currentText())
            if self._has_background and self.background_combo.count() > 0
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
            reference_images=combined_refs,
            shared_reference_images=shared_refs,
            scene_reference_images=scene_refs,
            scene_ref_first=scene_first,
            credit_ceiling=ceiling if ceiling > 0 else None,
        )
        return model_id, settings

    def _create_project(self) -> None:
        dialog_title = (
            tr("studio.dlg.new_image_project")
            if self._media_type == "image"
            else tr("studio.dlg.new_video_project")
        )
        name, ok = QInputDialog.getText(self, dialog_title, tr("studio.dlg.project_name"))
        if not ok or not name.strip():
            return
        safe_slug = "".join(c if c.isalnum() or c in ("-", "_", " ") else "_" for c in name.strip()).strip()
        suggested = self._config.default_output_dir / (safe_slug or "Project")
        folder = QFileDialog.getExistingDirectory(
            self,
            tr("studio.dlg.select_output"),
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
            self,
            tr("studio.dlg.rename_project"),
            tr("studio.dlg.new_project_name"),
            text=self._current_project.name,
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
            tr("studio.dlg.delete_project"),
            tr("studio.dlg.delete_project_confirm", name=self._current_project.name),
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
            self, tr("studio.dlg.select_output"), self._current_project.output_dir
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
            tr("studio.dlg.import_title"),
            "",
            tr("studio.dlg.import_filter"),
        )
        if not file_path:
            return
        try:
            items = self._project_service.parse_prompts_file(file_path)
            if not items:
                QMessageBox.information(self, tr("studio.dlg.import_title"), tr("studio.dlg.import_empty"))
                return
            model_id, settings = self._batch_template_settings()
            filtered_count = 0
            if self._media_type == "image":
                filtered_count = sum(
                    1
                    for it in items
                    if extract_image_prompt(it.prompt) != it.prompt.strip()
                )
            added = self._project_service.add_scenes(
                self._current_project.id,
                items,
                default_model=model_id,
                default_settings=settings,
                auto_duration_from_prompt=self._use_per_scene_duration(),
            )
            self._save_studio_preset(model_id, settings)
            self._load_project(self._current_project.id)
            if self._on_projects_changed:
                self._on_projects_changed()
            done_msg = (
                tr("studio.dlg.import_done_filtered", count=len(added), filtered=filtered_count)
                if filtered_count > 0
                else tr("studio.dlg.import_done", count=len(added))
            )
            QMessageBox.information(self, tr("studio.dlg.import_title"), done_msg)
        except Exception as exc:
            QMessageBox.warning(self, tr("studio.dlg.import_failed"), str(exc))

    def add_scenes_from_text(self, raw_text: str) -> list[GenerationJob]:
        """Parse pasted text (1 or multiple scenes) and add all parsed scenes to current project."""
        if not self._current_project:
            return []
        items = self._project_service.parse_pasted_prompts(raw_text)
        if not items:
            return []
        model_id, settings = self._batch_template_settings()
        added = self._project_service.add_scenes(
            self._current_project.id,
            items,
            default_model=model_id,
            default_settings=settings,
            auto_duration_from_prompt=self._use_per_scene_duration(),
        )
        self._save_studio_preset(model_id, settings)
        self._load_project(self._current_project.id)
        if added:
            self._selected_job_id = added[-1].id
            self._load_project(self._current_project.id, preserve_selection=True)
        if self._on_projects_changed:
            self._on_projects_changed()
        return added

    def _add_scene(self) -> None:
        if not self._current_project:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("studio.add_scene"))
        dlg.resize(600, 380)
        layout = QVBoxLayout(dlg)
        hint_lbl = QLabel(tr("studio.dlg.paste_scenes_hint"))
        hint_lbl.setWordWrap(True)
        layout.addWidget(hint_lbl)
        text_edit = QPlainTextEdit()
        text_edit.setPlaceholderText(
            "Scene 1 · Style & Setting: ...\nCharacters & Props: ...\n\nScene 2 · Style & Setting: ..."
        )
        layout.addWidget(text_edit, stretch=1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        raw_text = text_edit.toPlainText().strip()
        if not raw_text:
            return
        self.add_scenes_from_text(raw_text)

    def _delete_selected_scene(self) -> None:
        if self._selected_job_id is None or not self._current_project:
            return
        job = next((j for j in self._scenes if j.id == self._selected_job_id), None)
        if job and job.status in (JobStatus.SUBMITTING, JobStatus.PROCESSING, JobStatus.DOWNLOADING):
            QMessageBox.warning(
                self, tr("studio.dlg.cannot_delete_title"), tr("studio.dlg.cannot_delete_running")
            )
            return
        self._project_service._job_repo.delete(self._selected_job_id)  # noqa: SLF001
        self._selected_job_id = None
        self._load_project(self._current_project.id)
        if self._on_projects_changed:
            self._on_projects_changed()

    def _add_shared_reference_image(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("studio.dlg.select_shared_imgs"),
            "",
            tr("studio.dlg.image_filter"),
        )
        existing = set(self._list_ref_paths(self.shared_ref_list))
        added_any = False
        for p in paths:
            if p not in existing:
                self._append_ref_item(self.shared_ref_list, p)
                existing.add(p)
                added_any = True
        if added_any:
            self._on_batch_setting_changed()

    def _clear_shared_reference_images(self) -> None:
        if self.shared_ref_list.count() == 0:
            return
        self.shared_ref_list.clear()
        self._on_batch_setting_changed()

    def _add_reference_image(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("studio.dlg.select_scene_imgs"),
            "",
            tr("studio.dlg.image_filter"),
        )
        existing = set(self._list_ref_paths(self.ref_list))
        for p in paths:
            if p not in existing:
                self._append_ref_item(self.ref_list, p)
                existing.add(p)

    def _open_auto_match_dialog(self) -> None:
        if not self._current_project:
            return
        model_id, settings = self._current_editor_settings()
        spec = self._models_by_id.get(model_id)
        supports_m2v = bool(spec and "m2v" in spec.mode_names)
        shared_paths = self._list_ref_paths(self.shared_ref_list)
        image_projects = self._project_service.list_projects(media_type="image")

        dlg = AutoMatchReferencesDialog(
            image_projects=image_projects,
            current_mode=settings.mode,
            supports_m2v=supports_m2v,
            shared_count=len(shared_paths),
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        effective_mode = settings.mode
        if dlg.switch_m2v_chk.isVisible() and dlg.switch_m2v_chk.isChecked() and supports_m2v:
            effective_mode = "m2v"
            self._select_or_insert_combo(self.mode_combo, "m2v")
            model_id, settings = self._current_editor_settings()
            per_scene_dur = self._use_per_scene_duration()
            self._project_service.apply_settings_to_pending(
                self._current_project.id,
                model=model_id,
                template_settings=settings,
                preserve_per_scene_duration=per_scene_dur,
                auto_duration_from_prompt=per_scene_dur,
            )

        max_refs = self._current_max_refs(model_id, effective_mode)
        shared_to_sync = self._list_ref_paths(self.shared_ref_list) if dlg.sync_shared_chk.isChecked() else None

        try:
            result: ReferenceAssignmentResult = self._project_service.assign_ordered_scene_references(
                self._current_project.id,
                source_folder=dlg.source_folder,
                source_image_project_id=dlg.source_image_project_id,
                asset_repo=self._asset_repo,
                match_mode=dlg.match_mode,
                shared_references=shared_to_sync,
                scene_ref_first=self.scene_ref_first_chk.isChecked(),
                max_refs_per_scene=max_refs,
                include_failed=dlg.include_failed_chk.isChecked(),
            )
        except Exception as exc:
            QMessageBox.warning(self, tr("automatch.failed_title"), str(exc))
            return

        self._load_project(self._current_project.id, preserve_selection=True)
        lines = [tr("automatch.matched_count", count=result.updated_count)]
        if dlg.sync_shared_chk.isChecked() and shared_to_sync:
            lines.append(tr("automatch.synced_shared", count=len(shared_to_sync)))
        if result.unmatched_scenes:
            missing_preview = ", ".join(f"{n:03d}" for n in result.unmatched_scenes[:10])
            suffix = "..." if len(result.unmatched_scenes) > 10 else ""
            lines.append(tr("automatch.unmatched", list=f"{missing_preview}{suffix}"))
        if result.warnings:
            lines.append("")
            lines.append(tr("automatch.warnings_hdr"))
            lines.extend(result.warnings[:5])
            if len(result.warnings) > 5:
                lines.append(tr("automatch.more_warnings", count=len(result.warnings) - 5))
        QMessageBox.information(self, tr("automatch.complete_title"), "\n".join(lines))

    def _regenerate_selected_scene(self) -> None:
        if self._current_project is None or self._selected_job_id is None:
            return
        try:
            self._generation_service.retry_job(self._selected_job_id, force_regenerate=True)
            if not self._scheduler.is_running:
                self._generation_service.start_batch(self._current_project.id)
            self._load_project(self._current_project.id, preserve_selection=True)
        except Exception as exc:
            QMessageBox.warning(self, tr("monitor.dlg.retry_failed"), str(exc))

    def _save_selected_scene(self) -> bool:
        if self._selected_job_id is None or not self._current_project:
            return False
        prompt = self.prompt_edit.toPlainText().strip()
        if not prompt:
            QMessageBox.warning(self, tr("studio.dlg.validation"), tr("studio.dlg.prompt_empty"))
            return False
        model_id, settings = self._current_editor_settings()
        max_refs = self._current_max_refs(model_id, settings.mode)
        total_refs = len(settings.effective_reference_images())
        if max_refs is not None and total_refs > max_refs:
            QMessageBox.warning(
                self,
                tr("studio.dlg.too_many_refs_title"),
                tr(
                    "studio.dlg.too_many_refs_body",
                    mode=settings.mode,
                    model=model_id,
                    max_refs=max_refs,
                    total=total_refs,
                ),
            )
            return False
        try:
            existing_job = next((j for j in self._scenes if j.id == self._selected_job_id), None)
            prompt_changed = existing_job is None or prompt != existing_job.prompt.strip()
            per_scene_dur = self._use_per_scene_duration()
            if (
                self._media_type == "video"
                and per_scene_dur
                and prompt_changed
                and infer_video_duration_from_prompt(prompt) is not None
            ):
                auto_dur = True
            else:
                auto_dur = False

            self._project_service.update_scene(
                self._selected_job_id,
                prompt=prompt,
                model=model_id,
                settings=settings,
                auto_duration_from_prompt=auto_dur,
            )
            model_tpl, batch_tpl = self._batch_template_settings()
            self._save_studio_preset(model_tpl, batch_tpl)
            if self.auto_sync_chk.isChecked():
                self._project_service.apply_settings_to_pending(
                    self._current_project.id,
                    model=model_tpl,
                    template_settings=batch_tpl,
                    preserve_per_scene_duration=per_scene_dur,
                    auto_duration_from_prompt=False,
                )
            self._load_project(self._current_project.id, preserve_selection=True)
            return True
        except Exception as exc:
            QMessageBox.warning(self, tr("studio.dlg.save_failed"), str(exc))
            return False

    def _apply_settings_to_pending(self) -> None:
        if not self._current_project:
            return
        model_id, settings = self._batch_template_settings()
        self._save_studio_preset(model_id, settings)
        per_scene_dur = self._use_per_scene_duration()
        updated_count = self._project_service.apply_settings_to_pending(
            self._current_project.id,
            model=model_id,
            template_settings=settings,
            preserve_per_scene_duration=per_scene_dur,
            auto_duration_from_prompt=per_scene_dur,
        )
        max_refs = self._current_max_refs(model_id, settings.mode)
        self._load_project(self._current_project.id, preserve_selection=True)
        summary_parts = [settings.mode, settings.ratio, settings.resolution]
        if self._media_type == "video" and not per_scene_dur:
            summary_parts.append(f"{settings.duration}s")
        msg = tr(
            "studio.dlg.applied_body_per_scene_dur" if per_scene_dur else "studio.dlg.applied_body",
            count=updated_count,
            model=model_id,
            summary=", ".join(summary_parts),
            shared_count=len(settings.shared_reference_images),
        )
        if max_refs is not None:
            over = [
                j.scene_number
                for j in self._scenes
                if j.status == JobStatus.PENDING and len(j.settings.effective_reference_images()) > max_refs
            ]
            if over:
                msg += tr(
                    "studio.dlg.applied_over_limit",
                    count=len(over),
                    mode=settings.mode,
                    max_refs=max_refs,
                )
        QMessageBox.information(self, tr("studio.dlg.applied_title"), msg)

    def _start_generation(self) -> None:
        if not self._current_project:
            return
        if self._selected_job_id is not None and not self.prompt_edit.isReadOnly():
            self._save_selected_scene()
        elif self.auto_sync_chk.isChecked():
            model_tpl, batch_tpl = self._batch_template_settings()
            per_scene_dur = self._use_per_scene_duration()
            self._project_service.apply_settings_to_pending(
                self._current_project.id,
                model=model_tpl,
                template_settings=batch_tpl,
                preserve_per_scene_duration=per_scene_dur,
                auto_duration_from_prompt=per_scene_dur,
            )

        pending = self._project_service.list_scenes(self._current_project.id, status=JobStatus.PENDING)
        if not pending:
            QMessageBox.information(
                self, tr("studio.dlg.nothing_gen_title"), tr("studio.dlg.nothing_gen_body")
            )
            return
        self._generation_service.start_batch(self._current_project.id)
        if self._on_generation_started:
            self._on_generation_started(self._current_project.id)
