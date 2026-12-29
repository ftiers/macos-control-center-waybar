#!/usr/bin/env python3
"""Moteur de notifications toast intégrées et empilables (style macOS).

Utilisé automatiquement si aucun daemon org.freedesktop.Notifications n'est actif
sur le PC, ou en permanence si l'utilisateur choisit le mode "Intégrées macOS".
Gère jusqu'à 4 notifications empilées simultanément dans /run/user/$UID/macos-cc-toasts/.
"""
from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget

SLOTS_DIR = Path(f"/run/user/{os.getuid()}/macos-cc-toasts")
MAX_SLOTS = 4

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


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def acquire_slot() -> int:
    SLOTS_DIR.mkdir(parents=True, exist_ok=True)
    oldest_slot = 0
    oldest_mtime = float("inf")
    for slot in range(MAX_SLOTS):
        sf = SLOTS_DIR / f"slot-{slot}.pid"
        if not sf.exists():
            sf.write_text(f"{os.getpid()}\n", encoding="utf-8")
            return slot
        try:
            pid = int(sf.read_text(encoding="utf-8").strip())
            if not _pid_alive(pid):
                sf.write_text(f"{os.getpid()}\n", encoding="utf-8")
                return slot
            mt = sf.stat().st_mtime
            if mt < oldest_mtime:
                oldest_mtime = mt
                oldest_slot = slot
        except Exception:
            sf.write_text(f"{os.getpid()}\n", encoding="utf-8")
            return slot

    # Tous les emplacements occupés : remplace le plus ancien
    sf = SLOTS_DIR / f"slot-{oldest_slot}.pid"
    try:
        old_pid = int(sf.read_text(encoding="utf-8").strip())
        os.kill(old_pid, signal.SIGTERM)
        time.sleep(0.05)
    except Exception:
        pass
    sf.write_text(f"{os.getpid()}\n", encoding="utf-8")
    return oldest_slot


def release_slot(slot: int) -> None:
    sf = SLOTS_DIR / f"slot-{slot}.pid"
    try:
        if sf.exists() and sf.read_text(encoding="utf-8").strip() == str(os.getpid()):
            sf.unlink(missing_ok=True)
    except Exception:
        pass


class ToastNotification(QWidget):
    def __init__(self, title: str, body: str, icon: str = "", timeout_ms: int = 3200, slot: int = 0) -> None:
        super().__init__()
        self.slot = slot
        self.setWindowTitle(f"macos-cc-toast-{slot}" if slot > 0 else "macos-cc-toast")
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

        # Positionnement de secours (les règles labwc/Hyprland prennent le relais si définies)
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.right() - self.width() - 8
            y = geo.top() + 6 + slot * (self.height() + 8)
            self.move(x, y)

        QTimer.singleShot(max(1200, int(timeout_ms)), self.close)

    def mousePressEvent(self, event) -> None:
        self.close()


def main() -> None:
    title = sys.argv[1] if len(sys.argv) > 1 else "Centre de Contrôle"
    body = sys.argv[2] if len(sys.argv) > 2 else ""
    timeout_ms = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3].isdigit() else 3200
    icon = sys.argv[4] if len(sys.argv) > 4 else ""

    slot = acquire_slot()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("macos-cc-toast")
    app.setDesktopFileName("macos-cc-toast")
    signal.signal(signal.SIGTERM, lambda *_: app.quit())

    w = ToastNotification(title, body, icon=icon, timeout_ms=timeout_ms, slot=slot)
    w.show()
    try:
        rc = app.exec()
    finally:
        release_slot(slot)
    sys.exit(rc)


if __name__ == "__main__":
    main()
