"""UI layer exports."""

from dreamina_controller.ui.auth_dialog import AuthLoginDialog
from dreamina_controller.ui.dashboard import DashboardWidget
from dreamina_controller.ui.generation_monitor import GenerationMonitorWidget
from dreamina_controller.ui.main_window import MainWindow
from dreamina_controller.ui.project_editor import ProjectEditorWidget
from dreamina_controller.ui.settings import SettingsWidget
from dreamina_controller.ui.theme import DARK_THEME_QSS

__all__ = [
    "AuthLoginDialog",
    "DARK_THEME_QSS",
    "DashboardWidget",
    "GenerationMonitorWidget",
    "MainWindow",
    "ProjectEditorWidget",
    "SettingsWidget",
]
