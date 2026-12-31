#!/usr/bin/env python3
"""Applet zone de notification (StatusNotifier / QSystemTrayIcon) pour lxqt-panel et autres barres."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from PyQt6.QtCore import QRectF, Qt, QTimer  # noqa: E402
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon  # noqa: E402

import telemetry as tm  # noqa: E402
import updater  # noqa: E402

UI_SCRIPT = SRC_DIR / "control_center_ui.py"


def build_tooltip(
    snap: dict[str, Any] | None,
    cfg: dict[str, Any] | None = None,
    upd: dict[str, Any] | None = None,
) -> str:
    """Construit un tooltip synthétique à partir du snapshot d'état."""
    lines = ["Centre de Contrôle nEVOLYS"]
    if isinstance(snap, dict):
        wifi = snap.get("wifi") or {}
        if wifi.get("enabled"):
            ssid = wifi.get("ssid") or ""
            sig = wifi.get("signal")
            if wifi.get("connected") and ssid:
                lines.append(f"Wi-Fi : {ssid} ({sig}%)" if sig is not None else f"Wi-Fi : {ssid}")
            else:
                lines.append("Wi-Fi : déconnecté")
        else:
            lines.append("Wi-Fi : désactivé")

        vol = snap.get("volume") or {}
        if vol.get("volume") is not None:
            muted = " (muet)" if vol.get("muted") else ""
            lines.append(f"Volume : {vol.get('volume')}%{muted}")

        bri = snap.get("brightness") or {}
        if bri.get("percent") is not None:
            lines.append(f"Luminosité : {bri.get('percent')}%")

        bat = snap.get("battery") or {}
        if bat.get("percent") is not None:
            st = bat.get("status_label") or bat.get("status") or ""
            lines.append(f"Batterie : {bat.get('percent')}% {st}".strip())

        prof = snap.get("power_profile")
        if prof:
            lines.append(f"Profil : {prof}")

        flags: list[str] = []
        if snap.get("dnd"):
            flags.append("NPD")
        caff = snap.get("caffeine") or {}
        if isinstance(caff, dict) and caff.get("enabled"):
            flags.append("Caféine")
        if flags:
            lines.append("Actif : " + ", ".join(flags))

    if isinstance(upd, dict) and upd.get("update_available"):
        lat = updater.format_ver_build(str(upd.get("latest", "")), str(upd.get("latest_build", "")))
        ch = upd.get("channel", "production")
        lines.append(f"Mise à jour ({ch}) : {lat}")
    return "\n".join(lines)


def render_tray_icon(
    update_available: bool = False,
    dnd: bool = False,
    caffeine: bool = False,
) -> QIcon:
    """Dessine une icône style Centre de contrôle macOS lisible sur fond clair et sombre."""
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Deux pilules / curseurs empilés (symbole Control Center macOS)
    pen = QPen(QColor("#e5e5ea"), 3.2)
    painter.setPen(pen)

    # Curseur haut (actif à gauche)
    top_rect = QRectF(8, 12, 48, 16)
    painter.setBrush(QColor(255, 255, 255, 45))
    painter.drawRoundedRect(top_rect, 8, 8)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0a84ff") if not dnd else QColor("#bf5af2"))
    painter.drawEllipse(QRectF(10, 14, 12, 12))

    # Curseur bas (actif à droite)
    painter.setPen(pen)
    bot_rect = QRectF(8, 36, 48, 16)
    painter.setBrush(QColor(255, 255, 255, 45))
    painter.drawRoundedRect(bot_rect, 8, 8)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#ff9f0a") if caffeine else QColor("#30d158"))
    painter.drawEllipse(QRectF(42, 38, 12, 12))

    # Badge rouge si mise à jour disponible
    if update_available:
        painter.setBrush(QColor("#ff453a"))
        painter.setPen(QPen(QColor("#1c1c1e"), 2.0))
        painter.drawEllipse(QRectF(45, 5, 14, 14))

    painter.end()
    return QIcon(pm)


class ControlCenterTray:
    """Gestionnaire QSystemTrayIcon pour lxqt-panel et tout environnement StatusNotifier."""

    def __init__(self, app: QApplication) -> None:
        self.app = app
        self.cfg = tm.load_config()
        self.tray = QSystemTrayIcon(render_tray_icon(), self.app)
        self.tray.activated.connect(self._on_activated)

        self.menu = QMenu()
        self.act_open = QAction("Ouvrir Centre de Contrôle nEVOLYS", self.menu)
        self.act_open.triggered.connect(self._toggle_panel)
        self.menu.addAction(self.act_open)
        self.menu.addSeparator()

        self.act_saver = QAction("Économie d'énergie", self.menu)
        self.act_saver.setCheckable(True)
        self.act_saver.triggered.connect(lambda: self._set_profile("power-saver"))
        self.menu.addAction(self.act_saver)

        self.act_balanced = QAction("Équilibré", self.menu)
        self.act_balanced.setCheckable(True)
        self.act_balanced.triggered.connect(lambda: self._set_profile("balanced"))
        self.menu.addAction(self.act_balanced)

        self.act_perf = QAction("Performance", self.menu)
        self.act_perf.setCheckable(True)
        self.act_perf.triggered.connect(lambda: self._set_profile("performance"))
        self.menu.addAction(self.act_perf)
        self.menu.addSeparator()

        self.act_dnd = QAction("Ne pas déranger", self.menu)
        self.act_dnd.setCheckable(True)
        self.act_dnd.triggered.connect(self._toggle_dnd)
        self.menu.addAction(self.act_dnd)

        self.act_caff = QAction("Caféine", self.menu)
        self.act_caff.setCheckable(True)
        self.act_caff.triggered.connect(self._toggle_caffeine)
        self.menu.addAction(self.act_caff)
        self.menu.addSeparator()

        self.act_quit = QAction("Quitter l'icône", self.menu)
        self.act_quit.triggered.connect(self.app.quit)
        self.menu.addAction(self.act_quit)

        self.tray.setContextMenu(self.menu)
        self._last_icon_state: tuple[bool, bool, bool] | None = None

        self.timer = QTimer(self.app)
        interval_ms = max(2000, int(self.cfg.get("refresh_interval", 3)) * 1000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(interval_ms)

        self.refresh()
        self.tray.show()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._toggle_panel()

    def _toggle_panel(self) -> None:
        subprocess.Popen(
            [sys.executable, str(UI_SCRIPT), "--toggle"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def _set_profile(self, profile: str) -> None:
        tm.set_power_profile(profile)
        tm.write_snapshot()
        self.refresh()

    def _toggle_dnd(self) -> None:
        tm.toggle_dnd()
        tm.write_snapshot()
        self.refresh()

    def _toggle_caffeine(self) -> None:
        tm.toggle_caffeine()
        tm.write_snapshot()
        self.refresh()

    def refresh(self) -> None:
        self.cfg = tm.load_config()
        snap = tm.read_snapshot()
        ch = updater.normalize_channel(self.cfg.get("update_channel", "production"))
        upd = updater.get_cached_update_status(tm.APP_VERSION, tm.APP_BUILD, channel=ch)

        prof = str((snap or {}).get("power_profile") or "")
        dnd = bool((snap or {}).get("dnd")) if snap is not None else tm.is_dnd_enabled(self.cfg)
        caff_raw = (snap or {}).get("caffeine") if snap is not None else tm.get_caffeine_status()
        caff = bool(caff_raw.get("enabled")) if isinstance(caff_raw, dict) else False
        upd_avail = bool(upd.get("update_available", False))

        self.act_saver.setChecked(prof == "power-saver")
        self.act_balanced.setChecked(prof == "balanced")
        self.act_perf.setChecked(prof == "performance")
        self.act_dnd.setChecked(dnd)
        self.act_caff.setChecked(caff)

        icon_state = (upd_avail, dnd, caff)
        if icon_state != self._last_icon_state:
            self.tray.setIcon(render_tray_icon(upd_avail, dnd, caff))
            self._last_icon_state = icon_state

        self.tray.setToolTip(build_tooltip(snap, self.cfg, upd))


def is_waybar_module_active() -> bool:
    """Retourne True si Waybar tourne déjà avec le module Control Center intégré."""
    res = subprocess.run(["pgrep", "-x", "waybar"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if res.returncode != 0:
        return False
    wb_cfg = tm.WAYBAR_CFG
    if not wb_cfg.is_file():
        return False
    try:
        txt = wb_cfg.read_text(encoding="utf-8", errors="ignore")
        return any(k in txt for k in ("macos-cc-waybar", "waybar_module.py", "custom/macos-cc", "custom/control-center"))
    except Exception:
        return False


def main() -> int:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    force = "--force" in sys.argv[1:]
    if not force and is_waybar_module_active():
        print("Module Waybar Control Center déjà actif : icône tray non nécessaire.", file=sys.stderr)
        return 0

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("control-center-tray")

    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("Aucun system tray (StatusNotifier) détecté dans cette session.", file=sys.stderr)
        return 1

    ControlCenterTray(app)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
