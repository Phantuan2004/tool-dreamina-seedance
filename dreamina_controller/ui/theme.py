"""Neutral dark theme stylesheet and shared UI formatting helpers."""

from __future__ import annotations

from datetime import datetime, timezone

from dreamina_controller.models import JobStatus


DARK_THEME_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #121212;
    color: #EAECEF;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

QFrame#Sidebar {
    background-color: #1C1C1E;
    border-right: 1px solid #2A2E37;
}

QFrame#Card, QGroupBox {
    background-color: #1C1C1E;
    border: 1px solid #2A2E37;
    border-radius: 8px;
}

QGroupBox {
    margin-top: 12px;
    padding-top: 14px;
    font-weight: 600;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #B8BEC8;
}

QLabel#PageTitle {
    font-size: 20px;
    font-weight: 600;
    color: #F4F6F8;
}

QLabel#SectionTitle {
    font-size: 14px;
    font-weight: 600;
    color: #E2E6EC;
}

QLabel#MutedLabel {
    color: #9AA0A6;
    font-size: 12px;
}

QLabel#MetricValue {
    font-size: 24px;
    font-weight: 700;
    color: #F4F6F8;
}

QPushButton {
    background-color: #23272F;
    color: #EAECEF;
    border: 1px solid #353B47;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #2D323D;
    border-color: #4A5262;
}

QPushButton:pressed {
    background-color: #1B1E25;
}

QPushButton:disabled {
    background-color: #191B20;
    color: #626872;
    border-color: #252830;
}

QPushButton#PrimaryButton {
    background-color: #2F6F4E;
    border-color: #3B8760;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#PrimaryButton:hover {
    background-color: #39835D;
}

QPushButton#DangerButton {
    background-color: #5C2828;
    border-color: #7D3636;
    color: #FFFFFF;
}

QPushButton#DangerButton:hover {
    background-color: #723232;
}

QPushButton#NavButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    text-align: left;
    padding: 10px 14px;
    color: #B4BAC4;
    font-size: 13px;
}

QPushButton#NavButton:hover {
    background-color: #23272F;
    color: #F2F4F8;
}

QPushButton#NavButton[active="true"] {
    background-color: #23272F;
    border-color: #3A414E;
    color: #FFFFFF;
    font-weight: 600;
}

QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background-color: #23272F;
    color: #F0F2F5;
    border: 1px solid #343A46;
    border-radius: 6px;
    padding: 6px 8px;
    selection-background-color: #3C4B64;
}

QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #5C728A;
}

QComboBox::drop-down {
    border: none;
    width: 22px;
}

QTableWidget, QListWidget {
    background-color: #1C1C1E;
    alternate-background-color: #202227;
    color: #EAECEF;
    border: 1px solid #2A2E37;
    border-radius: 6px;
    gridline-color: #2A2E37;
    selection-background-color: #2C3545;
    selection-color: #FFFFFF;
}

QHeaderView::section {
    background-color: #23272F;
    color: #C7CDD6;
    border: none;
    border-right: 1px solid #2E333D;
    border-bottom: 1px solid #2E333D;
    padding: 6px 8px;
    font-weight: 600;
}

QScrollBar:vertical {
    background: #161618;
    width: 10px;
}

QScrollBar::handle:vertical {
    background: #333842;
    border-radius: 5px;
    min-height: 24px;
}

QStatusBar {
    background-color: #1C1C1E;
    color: #9AA0A6;
    border-top: 1px solid #2A2E37;
}
"""


STATUS_COLORS: dict[JobStatus, str] = {
    JobStatus.PENDING: "#9AA0A6",
    JobStatus.SUBMITTING: "#D29922",
    JobStatus.PROCESSING: "#58A6FF",
    JobStatus.COMPLETED: "#56D364",
    JobStatus.DOWNLOADING: "#79C0FF",
    JobStatus.VERIFIED: "#3FB950",
    JobStatus.FAILED: "#F85149",
    JobStatus.RETRY_WAIT: "#E3B341",
    JobStatus.UNKNOWN: "#DB6D28",
    JobStatus.CANCELLED: "#768390",
}


def status_color(status: JobStatus) -> str:
    return STATUS_COLORS.get(status, "#9AA0A6")


def format_timestamp_short(iso_ts: str | None) -> str:
    if not iso_ts:
        return "-"
    try:
        dt = datetime.fromisoformat(iso_ts)
        return dt.astimezone().strftime("%H:%M:%S")
    except ValueError:
        return iso_ts


def format_prompt_preview(prompt: str) -> str:
    """Flatten multi-line scene prompts for compact single-row table display."""
    parts = [line.strip() for line in prompt.splitlines() if line.strip()]
    return " | ".join(parts) if parts else prompt


def format_elapsed(submitted_at: str | None, completed_at: str | None = None) -> str:
    if not submitted_at:
        return "-"
    try:
        start = datetime.fromisoformat(submitted_at)
        end = datetime.fromisoformat(completed_at) if completed_at else datetime.now(timezone.utc)
        secs = max(0, int((end - start).total_seconds()))
        mins, rem = divmod(secs, 60)
        if mins >= 60:
            hrs, mins = divmod(mins, 60)
            return f"{hrs}h {mins:02d}m {rem:02d}s"
        if mins > 0:
            return f"{mins}m {rem:02d}s"
        return f"{rem}s"
    except ValueError:
        return "-"
