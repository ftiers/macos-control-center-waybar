#!/usr/bin/env python3
"""Moteur de notifications toast intégrées (style macOS) pour macos-control-center.

Utilisé automatiquement si aucun daemon org.freedesktop.Notifications n'est actif
sur le PC, ou en permanence si l'utilisateur choisit le mode "Intégrées macOS".
"""
from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget

TOAST_PID_FILE = Path(f"/run/user/{os.getuid()}/macos-cc-toast.pid")

TOAST_QSS = """
QWidget#ToastBox {
    background-color: rgba(28, 28, 34, 244);
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 14px;
    color: #f5f5f7;
    font-family: "Inter", "Font Awesome 6 Free Solid", sans-serif;
}
QLabel#ToastIcon {
    font-family: "Font Awesome 6 Free Solid", "Inter", sans-serif;
    font-size: 18px;
    color: #64d2ff;
    background: rgba(100, 210, 255, 0.16);
    border-radius: 16px;
    min-width: 32px;
    max-width: 32px;
    min-height: 32px;
    max-height: 32px;
}
QLabel#ToastTitle {
    font-size: 12px;
    font-weight: 700;
    color: #ffffff;
}
QLabel#ToastBody {
    font-size: 11px;
    color: rgba(235, 235, 245, 0.78);
}
"""


class ToastNotification(QWidget):
    def __init__(self, title: str, body: str, icon: str = "", timeout_ms: int = 3200) -> None:
        super().__init__()
        self.setWindowTitle("macos-cc-toast")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedWidth(356)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        box = QWidget(self)
        box.setObjectName("ToastBox")
        outer.addWidget(box)

        row = QHBoxLayout(box)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(10)

        lbl_ic = QLabel(icon)
        lbl_ic.setObjectName("ToastIcon")
        lbl_ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(lbl_ic)

        col = QVBoxLayout()
        col.setSpacing(2)
        lbl_t = QLabel(title)
        lbl_t.setObjectName("ToastTitle")
        lbl_t.setWordWrap(True)
        col.addWidget(lbl_t)

        if body:
            lbl_b = QLabel(body)
            lbl_b.setObjectName("ToastBody")
            lbl_b.setWordWrap(True)
            col.addWidget(lbl_b)
        row.addLayout(col, 1)

        self.setStyleSheet(TOAST_QSS)
        self.adjustSize()
        QTimer.singleShot(max(1200, int(timeout_ms)), self.close)

    def mousePressEvent(self, event) -> None:
        self.close()


def replace_previous_toast() -> None:
    if TOAST_PID_FILE.is_file():
        try:
            pid = int(TOAST_PID_FILE.read_text(encoding="utf-8").strip())
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
        TOAST_PID_FILE.unlink(missing_ok=True)


def main() -> None:
    title = sys.argv[1] if len(sys.argv) > 1 else "Centre de Contrôle"
    body = sys.argv[2] if len(sys.argv) > 2 else ""
    timeout_ms = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3].isdigit() else 3200
    icon = sys.argv[4] if len(sys.argv) > 4 else ""

    replace_previous_toast()
    TOAST_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOAST_PID_FILE.write_text(f"{os.getpid()}\n", encoding="utf-8")

    app = QApplication(sys.argv[:1])
    app.setApplicationName("macos-cc-toast")
    app.setDesktopFileName("macos-cc-toast")
    signal.signal(signal.SIGTERM, lambda *_: app.quit())

    w = ToastNotification(title, body, icon=icon, timeout_ms=timeout_ms)
    w.show()
    try:
        rc = app.exec()
    finally:
        try:
            if TOAST_PID_FILE.is_file() and TOAST_PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                TOAST_PID_FILE.unlink(missing_ok=True)
        except Exception:
            pass
    sys.exit(rc)


if __name__ == "__main__":
    main()
