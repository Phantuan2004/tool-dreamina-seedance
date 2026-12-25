"""Shared official OAuth login dialog and logout helpers for Dreamina CLI."""

from __future__ import annotations

import threading
import time
from typing import Callable

from PyQt6.QtCore import Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QDesktopServices
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from dreamina_controller.adapters.dreamina import (
    AuthChallenge,
    AuthLoginResult,
    DreaminaAdapter,
    DreaminaCliError,
)
from dreamina_controller.ui.async_worker import run_in_background


class _AuthWaitThread(QThread):
    """Polls `dreamina-canvas auth wait` in short cancellable chunks off the UI thread."""

    authenticated = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(
        self,
        adapter: DreaminaAdapter,
        device_code: str,
        *,
        chunk_seconds: int = 5,
        max_wait_seconds: int = 300,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._adapter = adapter
        self._device_code = device_code
        self._chunk_seconds = max(1, chunk_seconds)
        self._max_wait_seconds = max(self._chunk_seconds, max_wait_seconds)
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        deadline = time.monotonic() + self._max_wait_seconds
        while not self._cancel_event.is_set():
            remaining = int(deadline - time.monotonic())
            if remaining <= 0:
                self.failed.emit("Sign-in timed out after 5 minutes. Please try again.")
                return
            wait_sec = min(self._chunk_seconds, remaining)
            try:
                res = self._adapter.wait_for_login(self._device_code, timeout_seconds=wait_sec)
            except DreaminaCliError as exc:
                if self._cancel_event.is_set():
                    return
                if exc.error_code == 40014:
                    self.failed.emit("Authorization link expired. Please click Sign In again.")
                    return
                self.failed.emit(exc.message)
                return
            except Exception as exc:
                if not self._cancel_event.is_set():
                    self.failed.emit(str(exc))
                return

            if res.status == "logged_in":
                self.authenticated.emit()
                return


class AuthLoginDialog(QDialog):
    """Guides user through official Dreamina CLI OAuth browser sign-in."""

    def __init__(
        self,
        adapter: DreaminaAdapter,
        *,
        force: bool = False,
        wait_chunk_seconds: int = 5,
        max_wait_seconds: int = 300,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._adapter = adapter
        self._force = force
        self._wait_chunk_seconds = wait_chunk_seconds
        self._max_wait_seconds = max_wait_seconds
        self._workers: list[QThread] = []
        self._wait_thread: _AuthWaitThread | None = None
        self._auth_url: str = ""

        self.setWindowTitle("Sign In to Dreamina CLI")
        self.setMinimumWidth(520)
        self._build_ui()
        QTimer.singleShot(20, self._begin_login)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        title = QLabel("Dreamina Official Authorization")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        self.status_lbl = QLabel("Starting official Dreamina sign-in flow...")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        self.code_lbl = QLabel("")
        self.code_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.code_lbl.setStyleSheet(
            "font-size: 20px; font-weight: 700; color: #56D364; "
            "background-color: #23272F; padding: 8px 12px; border-radius: 6px;"
        )
        self.code_lbl.hide()
        layout.addWidget(self.code_lbl)

        url_row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setReadOnly(True)
        self.url_edit.hide()
        self.open_browser_btn = QPushButton("Open Authorization Page")
        self.open_browser_btn.clicked.connect(self._open_auth_page)
        self.open_browser_btn.hide()
        self.copy_link_btn = QPushButton("Copy Link")
        self.copy_link_btn.clicked.connect(self._copy_auth_link)
        self.copy_link_btn.hide()

        url_row.addWidget(self.url_edit, stretch=1)
        url_row.addWidget(self.open_browser_btn)
        url_row.addWidget(self.copy_link_btn)
        layout.addLayout(url_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)
        layout.addLayout(btn_row)

    def _begin_login(self) -> None:
        def _done(res: AuthLoginResult) -> None:
            if res.status in ("logged_in", "reused"):
                self.status_lbl.setText("Signed in to Dreamina CLI.")
                self.accept()
                return
            if res.status == "authorization_required" and res.challenge is not None:
                self._show_challenge_and_wait(res.challenge)
                return
            self.status_lbl.setText(f"Unexpected auth login response: {res.status or 'unknown'}")

        def _fail(err: str) -> None:
            self.status_lbl.setText(f"Sign-in failed: {err}")
            self.status_lbl.setStyleSheet("color: #F85149;")

        run_in_background(
            self,
            lambda: self._adapter.start_login(force=self._force, no_browser=False),
            on_success=_done,
            on_error=_fail,
            active_workers=self._workers,
        )

    def _show_challenge_and_wait(self, challenge: AuthChallenge) -> None:
        self._auth_url = challenge.verification_uri_complete or challenge.verification_uri
        self.status_lbl.setText(
            "Your browser should open the Dreamina authorization page automatically.\n"
            "Verify the code below matches the page and confirm sign-in (waiting up to 5 minutes):"
        )
        if challenge.user_code:
            self.code_lbl.setText(f"User Code: {challenge.user_code}")
            self.code_lbl.show()
        if self._auth_url:
            self.url_edit.setText(self._auth_url)
            self.url_edit.show()
            self.open_browser_btn.show()
            self.copy_link_btn.show()

        self._wait_thread = _AuthWaitThread(
            self._adapter,
            challenge.device_code,
            chunk_seconds=self._wait_chunk_seconds,
            max_wait_seconds=self._max_wait_seconds,
            parent=self,
        )
        self._wait_thread.authenticated.connect(self._on_authenticated)
        self._wait_thread.failed.connect(self._on_wait_failed)
        self._wait_thread.start()

    def _on_authenticated(self) -> None:
        self.status_lbl.setText("Authorization complete!")
        self.accept()

    def _on_wait_failed(self, err: str) -> None:
        self.status_lbl.setText(err)
        self.status_lbl.setStyleSheet("color: #F85149;")

    def _open_auth_page(self) -> None:
        if self._auth_url:
            QDesktopServices.openUrl(QUrl(self._auth_url))

    def _copy_auth_link(self) -> None:
        if self._auth_url:
            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(self._auth_url)

    def _stop_threads(self) -> None:
        if self._wait_thread is not None:
            self._wait_thread.request_cancel()
            self._wait_thread.wait(7000)
        for worker in list(self._workers):
            worker.wait(5000)

    def reject(self) -> None:
        self.cancel_btn.setEnabled(False)
        self.status_lbl.setText("Cancelling...")
        self._stop_threads()
        super().reject()

    def accept(self) -> None:
        self._stop_threads()
        super().accept()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self._stop_threads()
        super().closeEvent(event)


def run_login_dialog(
    parent: QWidget,
    adapter: DreaminaAdapter,
    *,
    on_authenticated: Callable[[], None] | None = None,
    force: bool = False,
) -> bool:
    """Open AuthLoginDialog and invoke on_authenticated if sign-in succeeded."""
    dlg = AuthLoginDialog(adapter, force=force, parent=parent)
    accepted = dlg.exec() == QDialog.DialogCode.Accepted
    if accepted and on_authenticated is not None:
        on_authenticated()
    return accepted


def run_logout_flow(
    parent: QWidget,
    adapter: DreaminaAdapter,
    active_workers: list[QThread],
    *,
    on_logged_out: Callable[[], None] | None = None,
) -> None:
    """Confirm sign-out with user and run `dreamina-canvas auth logout` off the UI thread."""
    reply = QMessageBox.question(
        parent,
        "Sign Out of Dreamina CLI",
        "Sign out of the current Dreamina CLI profile?\n"
        "You will need to sign in again before submitting or polling jobs.",
    )
    if reply != QMessageBox.StandardButton.Yes:
        return

    def _done(_logged_out: bool) -> None:
        if on_logged_out is not None:
            on_logged_out()

    def _fail(err: str) -> None:
        QMessageBox.warning(parent, "Sign Out Failed", err)

    run_in_background(
        parent,
        adapter.logout,
        on_success=_done,
        on_error=_fail,
        active_workers=active_workers,
    )
