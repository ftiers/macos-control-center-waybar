#!/usr/bin/env python3
"""Centre de Contrôle macOS (PyQt6) pour Waybar + labwc (LXQt).

- Toujours positionné juste sous la Waybar (en haut à droite de eDP-1 via labwc)
- Sans aucune barre de défilement (hauteur adaptée dynamiquement à chaque onglet)
- Wi-Fi, Bluetooth, Luminosité/Écran, Son/Micro/Sorties, Profil CPU,
  Modes Batterie Dell (Éco / Normal / Travel), Télémétrie complète,
  Automatisation Secteur/Batterie et Paramétrage Waybar.
"""
from __future__ import annotations

import os
import socket
import sys

SOCK_PATH = f"/run/user/{os.getuid()}/control-center-plugin.sock"


def _send_to_existing_instance(open_settings: bool = False) -> bool:
    """Envoie 'toggle' ou 'settings' instantanément au daemon UI via socket UNIX (< 1 ms)."""
    if not os.path.exists(SOCK_PATH):
        return False
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.6)
        s.connect(SOCK_PATH)
        s.sendall(b"settings\n" if open_settings else b"toggle\n")
        s.close()
        return True
    except (ConnectionRefusedError, FileNotFoundError):
        try:
            os.unlink(SOCK_PATH)
        except OSError:
            pass
        return False
    except Exception:
        return False


# Fast-path IPC avant TOUT import lourd (stdlib étendue, PyQt6, telemetry) : ~8x plus rapide au clic
if __name__ == "__main__":
    _cli_args = sys.argv[1:]
    if ("--toggle" in _cli_args or "--settings" in _cli_args) and _send_to_existing_instance(
        open_settings=("--settings" in _cli_args)
    ):
        raise SystemExit(0)

from concurrent.futures import ThreadPoolExecutor
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

PID_FILE = Path(f"/run/user/{os.getuid()}/control-center-plugin.pid")

from PyQt6.QtCore import PYQT_VERSION_STR, QEvent, QPoint, QSize, QSocketNotifier, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QHelpEvent, QKeyEvent
from PyQt6.QtNetwork import QLocalServer
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox as _QtComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n
import layer_shell
import telemetry as tm
import updater

from ui_style import QSS, AutoHeightStack


class QComboBox(_QtComboBox):
    """QComboBox dont la liste déroulante reste ancrée dans la fenêtre parente.

    Sous Wayland avec LayerShellQt::Shell::useLayerShell(), les popups natifs
    Qt.Popup deviennent des surfaces zwlr_layer_surface_v1 plein écran
    (set_anchor=15, set_size=0x0). Cette sous-classe affiche un overlay enfant
    QListWidget directement dans la fenêtre principale.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._overlay: QListWidget | None = None
        self._app_filter_installed = False

    def is_popup_open(self) -> bool:
        return self._overlay is not None and self._overlay.isVisible()

    def showPopup(self) -> None:
        if self.count() == 0:
            return
        host = self.window()
        if host is None or host is self or not host.isVisible():
            super().showPopup()
            return

        # Ferme un éventuel autre overlay déjà ouvert dans la même fenêtre
        for other in host.findChildren(QComboBox):
            if other is not self and other.is_popup_open():
                other.hidePopup()

        self.hidePopup()
        lw = QListWidget(host)
        lw.setObjectName("ComboOverlayPopup")
        lw.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lw.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        lw.setMouseTracking(True)
        lw.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for i in range(self.count()):
            lw.addItem(self.itemText(i))
        cur = self.currentIndex()
        if 0 <= cur < lw.count():
            lw.setCurrentRow(cur)

        margin = 6
        fm = lw.fontMetrics()
        max_text_w = max((fm.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=80)
        desired_w = min(max_text_w + 36, max(120, host.width() - 2 * margin))
        popup_w = max(min(self.width(), max_text_w + 56), desired_w)
        popup_w = min(popup_w, max(120, host.width() - 2 * margin))
        row_h = max(34, fm.height() + 18)
        frame_pad = 14
        min_rows = min(self.count(), 2)
        min_h = min_rows * row_h + frame_pad
        desired_h = min(self.count() * row_h + frame_pad, 240)

        top_left = self.mapTo(host, QPoint(0, 0))
        space_below = host.height() - (top_left.y() + self.height()) - margin - 3
        space_above = top_left.y() - margin - 3

        if space_below >= min_h and (space_below >= desired_h or space_below >= space_above):
            popup_h = min(desired_h, space_below)
            y = top_left.y() + self.height() + 3
        elif space_above >= min_h:
            popup_h = min(desired_h, space_above)
            y = max(margin, top_left.y() - popup_h - 3)
        elif space_below >= space_above:
            popup_h = min(desired_h, max(min_h, space_below))
            y = max(margin, min(top_left.y() + self.height() + 3, host.height() - popup_h - margin))
        else:
            popup_h = min(desired_h, max(min_h, space_above))
            y = max(margin, top_left.y() - popup_h - 3)

        x = min(max(margin, top_left.x()), max(margin, host.width() - popup_w - margin))
        y = min(max(margin, y), max(margin, host.height() - popup_h - margin))

        lw.setGeometry(x, y, popup_w, popup_h)
        lw.itemClicked.connect(self._on_overlay_item_clicked)
        lw.show()
        lw.raise_()
        lw.setFocus()
        self._overlay = lw

        app = QApplication.instance()
        if app is not None and not self._app_filter_installed:
            app.installEventFilter(self)
            self._app_filter_installed = True

    def _on_overlay_item_clicked(self, item) -> None:
        lw = self._overlay
        if lw is None:
            return
        idx = lw.row(item)
        self.hidePopup()
        if 0 <= idx < self.count():
            self.setCurrentIndex(idx)
            self.activated.emit(idx)

    def hidePopup(self) -> None:
        app = QApplication.instance()
        if app is not None and self._app_filter_installed:
            app.removeEventFilter(self)
            self._app_filter_installed = False
        if self._overlay is not None:
            lw = self._overlay
            self._overlay = None
            lw.hide()
            lw.deleteLater()
        super().hidePopup()

    def eventFilter(self, obj, event) -> bool:
        lw = self._overlay
        if lw is not None and lw.isVisible():
            et = event.type()
            if et == QEvent.Type.KeyPress:
                key = event.key()
                if key == Qt.Key.Key_Escape:
                    self.hidePopup()
                    return True
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    row = lw.currentRow()
                    self.hidePopup()
                    if 0 <= row < self.count():
                        self.setCurrentIndex(row)
                        self.activated.emit(row)
                    return True
            elif et == QEvent.Type.MouseButtonPress:
                if isinstance(obj, QWidget):
                    if obj is not lw and not lw.isAncestorOf(obj) and obj is not self and not self.isAncestorOf(obj):
                        self.hidePopup()
        return super().eventFilter(obj, event)

class _InWindowTooltipFilter(QWidget):
    """Remplace les QToolTip natifs par un overlay interne à la fenêtre sous LayerShellQt.

    Sous Wayland avec LayerShellQt::Shell::useLayerShell(), les fenêtres Qt.ToolTip
    deviennent des surfaces zwlr_layer_surface_v1 plein écran (set_anchor=15, set_size=0x0)
    qui masquent le panneau ou déclenchent sa fermeture au survol.
    """

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self._host = host
        self._lbl = QLabel(self)
        self._lbl.setWordWrap(True)
        self._lbl.setStyleSheet(
            "background-color: #1c1c21; color: #f5f5f7;"
            "border: 1px solid rgba(255, 255, 255, 0.22); border-radius: 6px;"
            "padding: 4px 8px; font-size: 10.5px;"
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hide()
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def eventFilter(self, obj, event) -> bool:
        et = event.type()
        if et == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            if isinstance(obj, QWidget) and (obj is self._host or self._host.isAncestorOf(obj)):
                tip = obj.toolTip()
                if tip and self._host.isVisible():
                    self._show_tip(obj, event.pos(), tip)
                else:
                    self.hide()
                return True
        elif et in (QEvent.Type.Leave, QEvent.Type.MouseButtonPress, QEvent.Type.Hide, QEvent.Type.KeyPress):
            if isinstance(obj, QWidget) and (obj is self._host or self._host.isAncestorOf(obj)):
                if self.isVisible():
                    self.hide()
        return False

    def _show_tip(self, target: QWidget, local_pos: QPoint, text: str) -> None:
        self._lbl.setText(text)
        self._lbl.adjustSize()
        max_w = max(140, min(320, self._host.width() - 16))
        if self._lbl.width() > max_w:
            self._lbl.setFixedWidth(max_w)
            self._lbl.adjustSize()
        w, h = self._lbl.sizeHint().width(), self._lbl.sizeHint().height()
        self._lbl.setGeometry(0, 0, w, h)
        p = target.mapTo(self._host, local_pos)
        margin = 6
        x = min(max(margin, p.x() + 10), max(margin, self._host.width() - w - margin))
        y = p.y() + 18
        if y + h + margin > self._host.height():
            y = max(margin, p.y() - h - 10)
        self.setGeometry(x, y, w, h)
        self.show()
        self.raise_()
        self._hide_timer.start(4000)


class ControlCenterWindow(QWidget):
    telemetry_ready = pyqtSignal(dict)
    bt_scan_ready = pyqtSignal(list)
    update_status_ready = pyqtSignal(dict)
    update_install_done = pyqtSignal(bool, str)

    def __init__(self, initial_tab: int = 0, resident: bool = False) -> None:
        super().__init__()
        self._resident = resident
        self._force_quit = False
        self.cfg = tm.load_config()
        self.lang = tm.get_active_lang(self.cfg)
        self._busy_refresh = False
        self._closing = False
        self._was_active = False
        self._shown_at = 0.0
        self._pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="macos-cc-ui")
        self._slider_dragging = False
        self._sink_map: list[str] = []
        self._source_map: list[str] = []
        self._disp_outputs: list[dict[str, Any]] = []
        self._disp_selected_out: str = ""
        self._disp_mode_specs: list[str] = []
        self._active_bt_card: str = ""
        self._bt_cards_list: list[dict[str, Any]] = []
        self._bt_scanning = False
        self._bt_new_devices: list[dict[str, str]] = []
        self._throttle_timers: dict[str, QTimer] = {}
        self._throttle_vals: dict[str, int] = {}
        self._bt_per_device_draft: dict[str, str] = dict(
            self.cfg.get("automation", {}).get("on_bt_audio", {}).get("per_device", {})
        )
        self._wifi_expanded = False
        self._bt_expanded = False
        self.telemetry_ready.connect(self._apply_telemetry)
        self.bt_scan_ready.connect(self._on_bt_scan_ready)
        self.update_status_ready.connect(self._apply_update_status)
        self.update_install_done.connect(self._on_update_install_done)
        self._latest_update_info: dict[str, Any] = updater.get_cached_update_status(
            tm.APP_VERSION,
            tm.APP_BUILD,
            channel=updater.normalize_channel(self.cfg.get("update_channel", "production")),
        )

        self.setWindowTitle(self.t("app_title"))
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(560)
        self._layer_shell_active = layer_shell.attach_panel(
            self, position=layer_shell.detect_waybar_position(tm.WAYBAR_CFG)
        )
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.applicationStateChanged.connect(self._on_app_state_changed)
            if self._layer_shell_active:
                self._tooltip_filter = _InWindowTooltipFilter(self)
                app.installEventFilter(self._tooltip_filter)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        self.root = QWidget(self)
        self.root.setObjectName("RootContainer")
        outer.addWidget(self.root)

        main_layout = QVBoxLayout(self.root)
        main_layout.setContentsMargins(12, 10, 12, 12)
        main_layout.setSpacing(8)

        # ---- Header : Onglets + Fermer ----
        header = QHBoxLayout()
        header.setSpacing(8)

        seg = QFrame()
        seg.setObjectName("SegmentedBar")
        seg_l = QHBoxLayout(seg)
        seg_l.setContentsMargins(3, 3, 3, 3)
        seg_l.setSpacing(3)

        self.tab_btns: list[QPushButton] = []
        tab_keys = ["tab_control", "tab_system", "tab_auto", "tab_config", "tab_about"]
        for idx, key in enumerate(tab_keys):
            b = QPushButton(self.t(key))
            b.setProperty("class", "TabBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=idx: self.switch_tab(i))
            seg_l.addWidget(b)
            self.tab_btns.append(b)
        header.addWidget(seg, 1)

        btn_close = QPushButton("✕")
        btn_close.setObjectName("CloseBtn")
        btn_close.setFixedSize(24, 24)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.close)
        header.addWidget(btn_close)
        main_layout.addLayout(header)

        # ---- Pages sans scrollbar ----
        self.stack = AutoHeightStack()
        main_layout.addWidget(self.stack)

        self.stack.addWidget(self._build_control_tab())
        self.stack.addWidget(self._build_system_tab())
        self.stack.addWidget(self._build_automation_tab())
        self.stack.addWidget(self._build_settings_tab())
        self.stack.addWidget(self._build_about_tab())
        self._power_page_idx = self.stack.addWidget(self._build_power_page())

        self.setStyleSheet(QSS)
        self.switch_tab(initial_tab)

        # Refresh périodique (2.5s) — actif UNIQUEMENT quand la fenêtre est visible (0 % CPU en arrière-plan)
        self.timer = QTimer(self)
        self.timer.setInterval(2500)
        self.timer.timeout.connect(lambda: self.trigger_refresh())
        if not self._resident:
            self.timer.start()

        # Pré-remplissage instantané depuis le snapshot daemon (zéro flash "…")
        snap = tm.read_snapshot(max_age_s=45.0)
        if snap is not None:
            self._apply_telemetry({
                "wifi": snap["wifi"],
                "bt": snap["bt"],
                "audio": snap["audio"],
                "power_profile": snap["power_profile"],
                "brightness": tm.get_brightness(),
                "display": {"outputs": [], "edp_hz": "60"},
                "battery": tm.get_battery_stats(lang=self.lang),
                "cpu": tm.get_cpu_stats(),
                "ram": tm.get_ram_stats(),
                "thermal": tm.get_thermal_and_fan(lang=self.lang),
                "dnd": tm.is_dnd_enabled(self.cfg),
                "caffeine": tm.get_caffeine_status(),
                "pomodoro": tm.get_pomodoro_status(notify_transition=False),
                "night": tm.get_night_light_status(),
                "media": {"available": False, "active": False},
            })

        if not self._resident:
            QTimer.singleShot(20, lambda: self.trigger_refresh(detailed=True))

    def t(self, key: str, **kwargs: Any) -> str:
        return i18n.tr(key, lang=self.lang, **kwargs)

    def _fit_height(self) -> None:
        cur = self.stack.currentWidget()
        if cur is not None:
            cur.updateGeometry()
            if cur.layout() is not None:
                cur.layout().invalidate()
                cur.layout().activate()
        self.stack.updateGeometry()
        if self.root.layout() is not None:
            self.root.layout().invalidate()
            self.root.layout().activate()
        self.root.updateGeometry()
        if self.layout() is not None:
            self.layout().invalidate()
            self.layout().activate()
        target_h = self.layout().sizeHint().height() if self.layout() is not None else self.sizeHint().height()
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self.resize(self.width(), target_h)

    # ------------------------------------------------------------------
    # TAB 1 : CONTRÔLE
    # ------------------------------------------------------------------
    def _build_control_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # --- Row 1 : Wi-Fi & Bluetooth ---
        conn_group = QVBoxLayout()
        conn_group.setContentsMargins(0, 0, 0, 0)
        conn_group.setSpacing(0)

        conn_row = QHBoxLayout()
        conn_row.setSpacing(8)

        # Wi-Fi Card
        self.wifi_card = self._make_card()
        self.wifi_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        wl = QHBoxLayout(self.wifi_card)
        wl.setContentsMargins(10, 8, 10, 8)
        wl.setSpacing(8)
        self.btn_wifi = QPushButton("")
        self.btn_wifi.setProperty("class", "CircleToggle")
        self.btn_wifi.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wifi.clicked.connect(self._on_wifi_toggle)
        wl.addWidget(self.btn_wifi)

        w_txt = QVBoxLayout()
        w_txt.setSpacing(1)
        w_title = QLabel(self.t("wifi"))
        w_title.setProperty("class", "Title")
        self.lbl_wifi_sub = QLabel("…")
        self.lbl_wifi_sub.setProperty("class", "Subtle")
        w_txt.addWidget(w_title)
        w_txt.addWidget(self.lbl_wifi_sub)
        wl.addLayout(w_txt, 1)

        self.btn_wifi_expand = QPushButton("▾")
        self.btn_wifi_expand.setProperty("class", "IconSmall")
        self.btn_wifi_expand.setFixedWidth(26)
        self.btn_wifi_expand.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wifi_expand.clicked.connect(self._toggle_wifi_list)
        wl.addWidget(self.btn_wifi_expand)
        conn_row.addWidget(self.wifi_card, 1)

        # Bluetooth Card
        self.bt_card = self._make_card()
        self.bt_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        bl = QHBoxLayout(self.bt_card)
        bl.setContentsMargins(10, 8, 10, 8)
        bl.setSpacing(8)
        self.btn_bt = QPushButton("")
        self.btn_bt.setProperty("class", "CircleToggle")
        self.btn_bt.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bt.clicked.connect(self._on_bt_toggle)
        bl.addWidget(self.btn_bt)

        b_txt = QVBoxLayout()
        b_txt.setSpacing(1)
        b_title = QLabel(self.t("bluetooth"))
        b_title.setProperty("class", "Title")
        self.lbl_bt_sub = QLabel("…")
        self.lbl_bt_sub.setProperty("class", "Subtle")
        b_txt.addWidget(b_title)
        b_txt.addWidget(self.lbl_bt_sub)
        bl.addLayout(b_txt, 1)

        self.btn_bt_expand = QPushButton("▾")
        self.btn_bt_expand.setProperty("class", "IconSmall")
        self.btn_bt_expand.setFixedWidth(26)
        self.btn_bt_expand.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bt_expand.clicked.connect(self._toggle_bt_list)
        bl.addWidget(self.btn_bt_expand)
        conn_row.addWidget(self.bt_card, 1)

        conn_group.addLayout(conn_row)

        # Connecteurs visuels liant la carte ouverte (gauche=Wi-Fi / droite=Bluetooth) à sa liste
        self.conn_connector = QWidget()
        self.conn_connector.setFixedHeight(7)
        self.conn_connector.setVisible(False)
        cc_l = QHBoxLayout(self.conn_connector)
        cc_l.setContentsMargins(0, 0, 0, 0)
        cc_l.setSpacing(8)

        left_slot = QHBoxLayout()
        left_slot.setContentsMargins(0, 0, 0, 0)
        self.wifi_connector = QFrame()
        self.wifi_connector.setProperty("class", "SubListConnector")
        self.wifi_connector.setFixedSize(44, 7)
        left_slot.addStretch()
        left_slot.addWidget(self.wifi_connector)
        left_slot.addStretch()

        right_slot = QHBoxLayout()
        right_slot.setContentsMargins(0, 0, 0, 0)
        self.bt_connector = QFrame()
        self.bt_connector.setProperty("class", "SubListConnector")
        self.bt_connector.setFixedSize(44, 7)
        right_slot.addStretch()
        right_slot.addWidget(self.bt_connector)
        right_slot.addStretch()

        cc_l.addLayout(left_slot, 1)
        cc_l.addLayout(right_slot, 1)
        conn_group.addWidget(self.conn_connector)

        # Panneaux dépliables Wi-Fi / Bluetooth
        self.wifi_list_frame = QFrame()
        self.wifi_list_frame.setProperty("class", "SubList")
        self.wifi_list_frame.setVisible(False)
        self.wifi_list_layout = QVBoxLayout(self.wifi_list_frame)
        self.wifi_list_layout.setContentsMargins(8, 6, 8, 6)
        self.wifi_list_layout.setSpacing(2)
        conn_group.addWidget(self.wifi_list_frame)

        self.bt_list_frame = QFrame()
        self.bt_list_frame.setProperty("class", "SubList")
        self.bt_list_frame.setVisible(False)
        self.bt_list_layout = QVBoxLayout(self.bt_list_frame)
        self.bt_list_layout.setContentsMargins(8, 6, 8, 6)
        self.bt_list_layout.setSpacing(2)
        conn_group.addWidget(self.bt_list_frame)

        lay.addLayout(conn_group)

        # --- Row 2 : Écran & Son côte à côte ---
        media_row = QHBoxLayout()
        media_row.setSpacing(8)

        # Écran
        disp_card = self._make_card()
        dl = QVBoxLayout(disp_card)
        dl.setContentsMargins(10, 8, 10, 8)
        dl.setSpacing(6)
        d_hdr = QHBoxLayout()
        self.lbl_disp_title = QLabel(f"  {self.t('screen')}")
        self.lbl_disp_title.setProperty("class", "Title")
        self.lbl_bri_pct = QLabel("…")
        self.lbl_bri_pct.setProperty("class", "Subtle")
        self.btn_hz = QPushButton("60 Hz")
        self.btn_hz.setProperty("class", "IconSmall")
        self.btn_hz.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hz.setToolTip(self.t("tip_hz"))
        self.btn_hz.clicked.connect(self._on_toggle_hz)

        btn_mon = QPushButton("")
        btn_mon.setProperty("class", "IconSmall")
        btn_mon.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_mon.setToolTip(self.t("tip_monitors"))
        btn_mon.clicked.connect(self._launch_display_tool)

        d_hdr.addWidget(self.lbl_disp_title)
        d_hdr.addStretch()
        d_hdr.addWidget(self.lbl_bri_pct)
        d_hdr.addWidget(self.btn_hz)
        d_hdr.addWidget(btn_mon)
        dl.addLayout(d_hdr)

        self.slider_bri = QSlider(Qt.Orientation.Horizontal)
        self.slider_bri.setRange(5, 100)
        self.slider_bri.sliderPressed.connect(lambda: setattr(self, "_slider_dragging", True))
        self.slider_bri.sliderReleased.connect(self._on_bri_released)
        self.slider_bri.valueChanged.connect(self._on_bri_changed)
        dl.addWidget(self.slider_bri)

        self.combo_disp_out = QComboBox()
        self.combo_disp_out.setToolTip(self.t("tip_disp_out"))
        self.combo_disp_out.activated.connect(self._on_disp_out_selected)
        dl.addWidget(self.combo_disp_out)

        self.combo_disp_mode = QComboBox()
        self.combo_disp_mode.setToolTip(self.t("tip_disp_mode"))
        self.combo_disp_mode.activated.connect(self._on_disp_mode_selected)
        dl.addWidget(self.combo_disp_mode)
        media_row.addWidget(disp_card, 1)

        # Son
        aud_card = self._make_card()
        al = QVBoxLayout(aud_card)
        al.setContentsMargins(10, 8, 10, 8)
        al.setSpacing(6)
        a_hdr = QHBoxLayout()
        self.lbl_aud_title = QLabel(f"  {self.t('sound')}")
        self.lbl_aud_title.setProperty("class", "Title")
        self.lbl_vol_pct = QLabel("…")
        self.lbl_vol_pct.setProperty("class", "Subtle")

        self.btn_mute = QPushButton("")
        self.btn_mute.setProperty("class", "IconSmall")
        self.btn_mute.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mute.setToolTip(self.t("tip_mute"))
        self.btn_mute.clicked.connect(self._on_toggle_mute)

        self.btn_mic = QPushButton("")
        self.btn_mic.setProperty("class", "IconSmall")
        self.btn_mic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mic.setToolTip(self.t("tip_mic_mute"))
        self.btn_mic.clicked.connect(self._on_toggle_mic)

        a_hdr.addWidget(self.lbl_aud_title)
        a_hdr.addStretch()
        a_hdr.addWidget(self.lbl_vol_pct)
        a_hdr.addWidget(self.btn_mute)
        a_hdr.addWidget(self.btn_mic)
        al.addLayout(a_hdr)

        self.slider_vol = QSlider(Qt.Orientation.Horizontal)
        self.slider_vol.setRange(0, 120)
        self.slider_vol.sliderPressed.connect(lambda: setattr(self, "_slider_dragging", True))
        self.slider_vol.sliderReleased.connect(self._on_vol_released)
        self.slider_vol.valueChanged.connect(self._on_vol_changed)
        al.addWidget(self.slider_vol)

        self.combo_sinks = QComboBox()
        self.combo_sinks.setToolTip(self.t("tip_sink"))
        self.combo_sinks.activated.connect(self._on_sink_selected)
        al.addWidget(self.combo_sinks)

        mic_row = QHBoxLayout()
        mic_row.setSpacing(6)
        self.lbl_mic_icon = QLabel("")
        self.lbl_mic_icon.setProperty("class", "Subtle")
        self.slider_mic = QSlider(Qt.Orientation.Horizontal)
        self.slider_mic.setRange(0, 150)
        self.slider_mic.setToolTip(self.t("tip_mic_slider"))
        self.slider_mic.sliderPressed.connect(lambda: setattr(self, "_slider_dragging", True))
        self.slider_mic.sliderReleased.connect(self._on_mic_released)
        self.slider_mic.valueChanged.connect(self._on_mic_changed)
        self.lbl_mic_pct = QLabel("100%")
        self.lbl_mic_pct.setProperty("class", "Subtle")
        self.lbl_mic_pct.setFixedWidth(36)
        self.lbl_mic_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        mic_row.addWidget(self.lbl_mic_icon)
        mic_row.addWidget(self.slider_mic, 1)
        mic_row.addWidget(self.lbl_mic_pct)
        al.addLayout(mic_row)

        self.combo_sources = QComboBox()
        self.combo_sources.setToolTip(self.t("tip_source"))
        self.combo_sources.activated.connect(self._on_source_selected)
        al.addWidget(self.combo_sources)
        media_row.addWidget(aud_card, 1)

        lay.addLayout(media_row)

        # --- Rangée rapide : Ne pas déranger, Mode Nuit & Caffeine ---
        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        self.btn_dnd = QPushButton(f"  {self.t('dnd')}")
        self.btn_dnd.setProperty("class", "ModePill")
        self.btn_dnd.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dnd.setToolTip(self.t("tip_dnd"))
        self.btn_dnd.clicked.connect(self._on_toggle_dnd)
        quick_row.addWidget(self.btn_dnd, 1)

        self.btn_night = QPushButton(f"  {self.t('night_light')}")
        self.btn_night.setProperty("class", "ModePill")
        self.btn_night.setCursor(Qt.CursorShape.PointingHandCursor)
        night_init = tm.get_night_light_status()
        self.btn_night.setEnabled(bool(night_init.get("available")))
        self.btn_night.setToolTip(self.t("tip_night") if night_init.get("available") else self.t("night_missing"))
        if not night_init.get("available"):
            self.btn_night.setCursor(Qt.CursorShape.ForbiddenCursor)
        self.btn_night.clicked.connect(self._on_toggle_night_light)
        quick_row.addWidget(self.btn_night, 1)

        self.btn_caffeine = QPushButton(f"  {self.t('caffeine')}")
        self.btn_caffeine.setProperty("class", "ModePill")
        self.btn_caffeine.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_caffeine.setToolTip(self.t("tip_caffeine"))
        self.btn_caffeine.clicked.connect(self._on_toggle_caffeine)
        quick_row.addWidget(self.btn_caffeine, 1)
        lay.addLayout(quick_row)

        # --- Bandeau Pomodoro optionnel (activable dans Config) ---
        self.pomo_card = self._make_card()
        self.pomo_card.setVisible(bool(self.cfg.get("pomodoro_enabled", False)))
        self.pomo_card.setToolTip("Pomodoro : 25 min Focus → 5 min Pause → 15 min Pause longue (toutes les 4 sessions)")
        pml = QHBoxLayout(self.pomo_card)
        pml.setContentsMargins(10, 6, 10, 6)
        pml.setSpacing(6)
        self.lbl_pomo_phase = QLabel(self.t("pomo_title"))
        self.lbl_pomo_phase.setProperty("class", "Title")
        self.lbl_pomo_time = QLabel("25:00")
        self.lbl_pomo_time.setProperty("class", "MonoValue")
        self.btn_pomo_toggle = QPushButton(self.t("pomo_start"))
        self.btn_pomo_toggle.setProperty("class", "IconSmall")
        self.btn_pomo_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pomo_toggle.clicked.connect(lambda: self._run_bg(lambda: tm.pomodoro_action("toggle"), 120))
        btn_pomo_reset = QPushButton(self.t("pomo_reset"))
        btn_pomo_reset.setProperty("class", "IconSmall")
        btn_pomo_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pomo_reset.clicked.connect(lambda: self._run_bg(lambda: tm.pomodoro_action("reset"), 120))
        btn_pomo_skip = QPushButton(self.t("pomo_skip"))
        btn_pomo_skip.setProperty("class", "IconSmall")
        btn_pomo_skip.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pomo_skip.clicked.connect(lambda: self._run_bg(lambda: tm.pomodoro_action("skip"), 120))
        pml.addWidget(self.lbl_pomo_phase, 1)
        pml.addWidget(self.lbl_pomo_time)
        pml.addWidget(self.btn_pomo_toggle)
        pml.addWidget(btn_pomo_reset)
        pml.addWidget(btn_pomo_skip)
        lay.addWidget(self.pomo_card)

        # --- Bandeau dynamique Média MPRIS (visible uniquement si lecteur actif) ---
        self.media_card = self._make_card()
        self.media_card.setVisible(False)
        medl = QHBoxLayout(self.media_card)
        medl.setContentsMargins(10, 6, 10, 6)
        medl.setSpacing(6)
        self.lbl_media_title = QLabel(self.t("media_none"))
        self.lbl_media_title.setProperty("class", "Title")
        btn_m_prev = QPushButton("")
        btn_m_prev.setProperty("class", "IconSmall")
        btn_m_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_m_prev.clicked.connect(lambda: self._run_bg(lambda: tm.media_action("previous"), 250))
        self.btn_m_play = QPushButton("")
        self.btn_m_play.setProperty("class", "IconSmall")
        self.btn_m_play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_m_play.clicked.connect(lambda: self._run_bg(lambda: tm.media_action("play-pause"), 250))
        btn_m_next = QPushButton("")
        btn_m_next.setProperty("class", "IconSmall")
        btn_m_next.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_m_next.clicked.connect(lambda: self._run_bg(lambda: tm.media_action("next"), 250))
        medl.addWidget(self.lbl_media_title, 1)
        medl.addWidget(btn_m_prev)
        medl.addWidget(self.btn_m_play)
        medl.addWidget(btn_m_next)
        lay.addWidget(self.media_card)

        # --- Bandeau dynamique Profil Casque Bluetooth ---
        self.bt_prof_card = self._make_card()
        self.bt_prof_card.setVisible(False)
        bpl = QHBoxLayout(self.bt_prof_card)
        bpl.setContentsMargins(10, 7, 10, 7)
        bpl.setSpacing(6)
        self.lbl_bt_card_name = QLabel("  BT")
        self.lbl_bt_card_name.setProperty("class", "Title")
        self.combo_bt_cards = QComboBox()
        self.combo_bt_cards.setToolTip(self.t("bt_card_select"))
        self.combo_bt_cards.setVisible(False)
        self.combo_bt_cards.activated.connect(self._on_bt_card_combo_selected)
        self.btn_bt_a2dp = QPushButton(self.t("bt_hifi"))
        self.btn_bt_a2dp.setProperty("class", "ModePill")
        self.btn_bt_a2dp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bt_a2dp.setToolTip(self.t("tip_bt_hifi"))
        self.btn_bt_a2dp.clicked.connect(lambda: self._on_set_bt_profile("a2dp"))
        self.btn_bt_hfp = QPushButton(self.t("bt_hfp"))
        self.btn_bt_hfp.setProperty("class", "ModePill")
        self.btn_bt_hfp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bt_hfp.setToolTip(self.t("tip_bt_hfp"))
        self.btn_bt_hfp.clicked.connect(lambda: self._on_set_bt_profile("hfp"))
        bpl.addWidget(self.lbl_bt_card_name, 1)
        bpl.addWidget(self.combo_bt_cards, 1)
        bpl.addWidget(self.btn_bt_a2dp)
        bpl.addWidget(self.btn_bt_hfp)
        lay.addWidget(self.bt_prof_card)

        # --- Row 3 : Profil CPU & Mode Batterie ---
        modes_card = self._make_card()
        ml = QGridLayout(modes_card)
        ml.setContentsMargins(10, 8, 10, 8)
        ml.setHorizontalSpacing(8)
        ml.setVerticalSpacing(6)

        cpu_m_lbl = QLabel(self.t("cpu_profile"))
        cpu_m_lbl.setProperty("class", "SectionLabel")
        bat_m_lbl = QLabel(self.t("bat_charge_mode"))
        bat_m_lbl.setProperty("class", "SectionLabel")
        ml.addWidget(cpu_m_lbl, 0, 0)
        ml.addWidget(bat_m_lbl, 0, 1)

        cpu_m_row = QHBoxLayout()
        cpu_m_row.setSpacing(4)
        self.btn_pprof: dict[str, QPushButton] = {}
        for key, tkey in [("power-saver", "cpu_eco"), ("balanced", "cpu_bal"), ("performance", "cpu_perf")]:
            b = QPushButton(self.t(tkey))
            b.setProperty("class", "ModePill")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._on_set_pprof(k))
            cpu_m_row.addWidget(b)
            self.btn_pprof[key] = b
        ml.addLayout(cpu_m_row, 1, 0)

        bat_m_row = QHBoxLayout()
        bat_m_row.setSpacing(4)
        self.btn_bmode: dict[str, QPushButton] = {}
        for key, tkey in [("eco", "bat_eco"), ("normal", "bat_normal"), ("travel", "bat_travel")]:
            b = QPushButton(self.t(tkey))
            b.setProperty("class", "ModePill")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip({"eco": "50% – 80%", "normal": "75% – 80%", "travel": "95% – 100%"}[key])
            b.clicked.connect(lambda _=False, k=key: self._on_set_bmode(k))
            bat_m_row.addWidget(b)
            self.btn_bmode[key] = b
        ml.addLayout(bat_m_row, 1, 1)
        lay.addWidget(modes_card)

        # --- Row 4 : Télémétrie + Batterie en direct ---
        tel_card = self._make_card()
        tl = QVBoxLayout(tel_card)
        tl.setContentsMargins(10, 8, 10, 8)
        tl.setSpacing(6)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)

        self.lbl_cpu_val = QLabel("CPU : …")
        self.lbl_cpu_val.setProperty("class", "MonoValue")
        self.bar_cpu = QProgressBar()
        self.bar_cpu.setTextVisible(False)

        self.lbl_ram_val = QLabel("RAM : …")
        self.lbl_ram_val.setProperty("class", "MonoValue")
        self.bar_ram = QProgressBar()
        self.bar_ram.setTextVisible(False)

        self.lbl_fan_val = QLabel(f"{self.t('fan')} : …")
        self.lbl_fan_val.setProperty("class", "Subtle")

        grid.addWidget(self.lbl_cpu_val, 0, 0)
        grid.addWidget(self.lbl_ram_val, 0, 1)
        grid.addWidget(self.bar_cpu, 1, 0)
        grid.addWidget(self.bar_ram, 1, 1)
        grid.addWidget(self.lbl_fan_val, 2, 0, 1, 2)
        tl.addLayout(grid)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background-color: rgba(255,255,255,0.08); max-height: 1px;")
        tl.addWidget(sep)

        self.lbl_bat_main = QLabel(f"{self.t('battery')} : …")
        self.lbl_bat_main.setProperty("class", "Title")
        self.lbl_bat_sub = QLabel("…")
        self.lbl_bat_sub.setProperty("class", "Subtle")
        self.lbl_bat_sub.setWordWrap(True)
        tl.addWidget(self.lbl_bat_main)
        tl.addWidget(self.lbl_bat_sub)
        lay.addWidget(tel_card)

        # --- Barre Power style LXQt (menu dédié) ---
        pwr_row = QHBoxLayout()
        pwr_row.setSpacing(8)
        btn_lock_fast = QPushButton(self.t("pwr_lock"))
        btn_lock_fast.setProperty("class", "ModePill")
        btn_lock_fast.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_lock_fast.setToolTip(self.t("pwr_desc_lock"))
        btn_lock_fast.clicked.connect(lambda: self._on_power_action("lock", "pwr_lock", False))

        btn_pwr_menu = QPushButton(self.t("pwr_menu_btn"))
        btn_pwr_menu.setProperty("class", "ModePill")
        btn_pwr_menu.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pwr_menu.clicked.connect(self._open_lxqt_power_dialog)

        pwr_row.addWidget(btn_lock_fast, 1)
        pwr_row.addWidget(btn_pwr_menu, 2)
        lay.addLayout(pwr_row)

        return page

    # ------------------------------------------------------------------
    # TAB 2 : SYSTÈME (2 COLONNES COMPACTES, ZÉRO SCROLLBAR)
    # ------------------------------------------------------------------
    def _build_system_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        c_bat = self._make_card()
        bl = QVBoxLayout(c_bat)
        bl.setContentsMargins(10, 8, 10, 8)
        bl.setSpacing(4)
        t1 = QLabel(self.t("sys_bat_title"))
        t1.setProperty("class", "Title")
        self.lbl_sys_bat = QLabel(self.t("loading"))
        self.lbl_sys_bat.setProperty("class", "Subtle")
        self.lbl_sys_bat.setWordWrap(True)
        bl.addWidget(t1)
        bl.addWidget(self.lbl_sys_bat)
        bl.addStretch()
        top_row.addWidget(c_bat, 1)

        c_th = self._make_card()
        thl = QVBoxLayout(c_th)
        thl.setContentsMargins(10, 8, 10, 8)
        thl.setSpacing(4)
        t2 = QLabel(self.t("sys_sensors_title"))
        t2.setProperty("class", "Title")
        self.lbl_sys_sensors = QLabel(self.t("loading"))
        self.lbl_sys_sensors.setProperty("class", "Subtle")
        self.lbl_sys_sensors.setWordWrap(True)
        thl.addWidget(t2)
        thl.addWidget(self.lbl_sys_sensors)
        thl.addStretch()
        top_row.addWidget(c_th, 1)
        lay.addLayout(top_row)

        c_disk = self._make_card()
        dl = QVBoxLayout(c_disk)
        dl.setContentsMargins(10, 8, 10, 8)
        dl.setSpacing(4)
        self.lbl_sys_disk = QLabel("  / : …")
        self.lbl_sys_disk.setProperty("class", "Title")
        self.bar_disk = QProgressBar()
        self.bar_disk.setTextVisible(False)
        dl.addWidget(self.lbl_sys_disk)
        dl.addWidget(self.bar_disk)
        lay.addWidget(c_disk)

        proc_row = QHBoxLayout()
        proc_row.setSpacing(8)

        c_pcpu = self._make_card()
        pcl = QVBoxLayout(c_pcpu)
        pcl.setContentsMargins(10, 8, 10, 8)
        pcl.setSpacing(3)
        t_pcpu = QLabel(self.t("sys_top_cpu"))
        t_pcpu.setProperty("class", "Title")
        self.lbl_sys_pcpu = QLabel("…")
        self.lbl_sys_pcpu.setProperty("class", "Subtle")
        self.lbl_sys_pcpu.setFont(QFont("monospace", 9))
        pcl.addWidget(t_pcpu)
        pcl.addWidget(self.lbl_sys_pcpu)
        proc_row.addWidget(c_pcpu, 1)

        c_pram = self._make_card()
        prl = QVBoxLayout(c_pram)
        prl.setContentsMargins(10, 8, 10, 8)
        prl.setSpacing(3)
        t_pram = QLabel(self.t("sys_top_ram"))
        t_pram.setProperty("class", "Title")
        self.lbl_sys_pram = QLabel("…")
        self.lbl_sys_pram.setProperty("class", "Subtle")
        self.lbl_sys_pram.setFont(QFont("monospace", 9))
        prl.addWidget(t_pram)
        prl.addWidget(self.lbl_sys_pram)
        proc_row.addWidget(c_pram, 1)
        lay.addLayout(proc_row)

        c_tools = self._make_card()
        tl = QHBoxLayout(c_tools)
        tl.setContentsMargins(8, 7, 8, 7)
        tl.setSpacing(5)
        tools = [
            (self.t("tool_mixer"), ["pavucontrol"]),
            (self.t("tool_bt"), ["blueman-manager"]),
            (self.t("tool_net"), ["nm-connection-editor"]),
            (self.t("tool_disp"), None),
            (self.t("tool_lxqt"), ["lxqt-config"]),
            (self.t("tool_waybar"), [str(Path.home() / ".local" / "bin" / "waybar-configurator")]),
        ]
        for label, cmd in tools:
            b = QPushButton(label)
            b.setProperty("class", "IconSmall")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            if cmd is None:
                b.clicked.connect(self._launch_display_tool)
            else:
                b.clicked.connect(lambda _=False, c=cmd: self._launch(c))
            tl.addWidget(b)
        lay.addWidget(c_tools)

        return page

    # ------------------------------------------------------------------
    # TAB 3 : AUTOMATISATION
    # ------------------------------------------------------------------
    def _build_automation_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        auto_cfg = self.cfg.get("automation", {})

        c_top = self._make_card()
        tl = QVBoxLayout(c_top)
        tl.setContentsMargins(10, 8, 10, 8)
        tl.setSpacing(5)
        hdr = QHBoxLayout()
        t_lbl = QLabel(self.t("auto_title"))
        t_lbl.setProperty("class", "Title")
        btn_now = QPushButton(self.t("auto_apply_now"))
        btn_now.setProperty("class", "IconSmall")
        btn_now.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_now.clicked.connect(lambda: self._on_apply_auto_profile(None))
        hdr.addWidget(t_lbl)
        hdr.addStretch()
        hdr.addWidget(btn_now)
        tl.addLayout(hdr)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(10)
        self.chk_auto_enabled = QCheckBox(self.t("auto_enable"))
        self.chk_auto_enabled.setChecked(bool(auto_cfg.get("enabled", True)))
        self.chk_auto_notify = QCheckBox(self.t("auto_notify"))
        self.chk_auto_notify.setChecked(bool(auto_cfg.get("notify", True)))
        self.chk_auto_startup = QCheckBox(self.t("auto_startup"))
        self.chk_auto_startup.setChecked(bool(auto_cfg.get("apply_on_startup", False)))
        opt_row.addWidget(self.chk_auto_enabled)
        opt_row.addWidget(self.chk_auto_notify)
        opt_row.addWidget(self.chk_auto_startup)
        opt_row.addStretch()
        tl.addLayout(opt_row)
        lay.addWidget(c_top)

        self.auto_widgets: dict[str, dict[str, Any]] = {}
        cards_row = QHBoxLayout()
        cards_row.setSpacing(8)
        cards_row.addWidget(self._build_auto_profile_card("on_battery", self.t("auto_unplugged"), "battery"), 1)
        cards_row.addWidget(self._build_auto_profile_card("on_ac", self.t("auto_plugged"), "ac"), 1)
        lay.addLayout(cards_row)

        bt_auto = auto_cfg.get("on_bt_audio", {})
        c_bt_auto = self._make_card()
        btal = QVBoxLayout(c_bt_auto)
        btal.setContentsMargins(10, 8, 10, 8)
        btal.setSpacing(5)

        bt_hdr = QHBoxLayout()
        bt_hdr.setSpacing(6)
        bt_t = QLabel(self.t("auto_bt_title"))
        bt_t.setProperty("class", "Title")
        self.chk_bt_auto = QCheckBox(self.t("auto_bt_enable"))
        self.chk_bt_auto.setChecked(bool(bt_auto.get("enabled", True)))
        self.chk_bt_sw_sink = QCheckBox(self.t("auto_bt_sink"))
        self.chk_bt_sw_sink.setChecked(bool(bt_auto.get("auto_switch_sink", True)))
        self.chk_bt_sw_src = QCheckBox(self.t("auto_bt_mic"))
        self.chk_bt_sw_src.setChecked(bool(bt_auto.get("auto_switch_source", True)))
        self.chk_bt_mic_vol = QCheckBox(self.t("auto_bt_gain"))
        self.chk_bt_mic_vol.setChecked(bool(bt_auto.get("mic_volume_change", True)))
        self.spin_bt_mic_vol = QSpinBox()
        self.spin_bt_mic_vol.setRange(0, 150)
        self.spin_bt_mic_vol.setSuffix("%")
        self.spin_bt_mic_vol.setValue(int(bt_auto.get("mic_volume", 100)))
        self.spin_bt_mic_vol.setEnabled(self.chk_bt_mic_vol.isChecked())
        self.chk_bt_mic_vol.toggled.connect(self.spin_bt_mic_vol.setEnabled)
        btn_bt_apply = QPushButton(self.t("auto_bt_apply"))
        btn_bt_apply.setProperty("class", "IconSmall")
        btn_bt_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_bt_apply.clicked.connect(self._on_apply_bt_auto)
        bt_hdr.addWidget(bt_t)
        bt_hdr.addStretch()
        bt_hdr.addWidget(self.chk_bt_auto)
        bt_hdr.addWidget(self.chk_bt_sw_sink)
        bt_hdr.addWidget(self.chk_bt_sw_src)
        bt_hdr.addWidget(self.chk_bt_mic_vol)
        bt_hdr.addWidget(self.spin_bt_mic_vol)
        bt_hdr.addWidget(btn_bt_apply)
        btal.addLayout(bt_hdr)

        bt_row2 = QHBoxLayout()
        bt_row2.setSpacing(6)
        lbl_def = QLabel(self.t("auto_bt_default"))
        lbl_def.setProperty("class", "Subtle")
        self.combo_bt_default = QComboBox()
        for val, tkey in [("hfp", "auto_bt_hfp"), ("a2dp", "auto_bt_a2dp"), ("unchanged", "unchanged_long")]:
            self.combo_bt_default.addItem(self.t(tkey), val)
        cur_def = str(bt_auto.get("default_profile", "hfp"))
        idx_def = self.combo_bt_default.findData(cur_def)
        if idx_def >= 0:
            self.combo_bt_default.setCurrentIndex(idx_def)

        lbl_dev = QLabel(self.t("auto_bt_per_dev"))
        lbl_dev.setProperty("class", "Subtle")
        self.combo_bt_dev = QComboBox()
        paired_audio = tm.get_paired_bt_audio_devices()
        if paired_audio:
            for dev in paired_audio:
                self.combo_bt_dev.addItem(dev["name"], dev["mac"])
        else:
            self.combo_bt_dev.addItem(self.t("auto_bt_none"), "")
        self.combo_bt_dev.currentIndexChanged.connect(self._on_bt_dev_combo_changed)

        self.combo_bt_dev_rule = QComboBox()
        for val, tkey in [("default", "auto_bt_follow"), ("hfp", "auto_bt_hfp"), ("a2dp", "auto_bt_a2dp"), ("unchanged", "unchanged")]:
            self.combo_bt_dev_rule.addItem(self.t(tkey), val)
        self.combo_bt_dev_rule.activated.connect(self._on_bt_dev_rule_changed)
        self._on_bt_dev_combo_changed()

        bt_row2.addWidget(lbl_def)
        bt_row2.addWidget(self.combo_bt_default, 1)
        bt_row2.addWidget(lbl_dev)
        bt_row2.addWidget(self.combo_bt_dev, 1)
        bt_row2.addWidget(self.combo_bt_dev_rule, 1)
        btal.addLayout(bt_row2)
        lay.addWidget(c_bt_auto)

        # Carte Capot fermé (systemd-logind)
        lid_cur = tm.get_lid_policy()
        c_lid = self._make_card()
        ll = QVBoxLayout(c_lid)
        ll.setContentsMargins(10, 7, 10, 7)
        ll.setSpacing(5)
        lid_hdr = QHBoxLayout()
        lid_t = QLabel(self.t("lid_title"))
        lid_t.setProperty("class", "Title")
        btn_lid_apply = QPushButton(self.t("lid_apply"))
        btn_lid_apply.setProperty("class", "IconSmall")
        btn_lid_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_lid_apply.clicked.connect(self._on_apply_lid_policy)
        lid_hdr.addWidget(lid_t)
        lid_hdr.addStretch()
        lid_hdr.addWidget(btn_lid_apply)
        ll.addLayout(lid_hdr)

        lid_row = QHBoxLayout()
        lid_row.setSpacing(6)
        lid_opts = [
            ("suspend", "lid_suspend"),
            ("hibernate", "lid_hibernate"),
            ("suspend-then-hibernate", "lid_sth"),
            ("lock", "lid_lock"),
            ("ignore", "lid_ignore"),
            ("poweroff", "lid_poweroff"),
        ]

        def make_lid_combo(cur_val: str) -> QComboBox:
            cb = QComboBox()
            sel = 0
            for idx, (val, tkey) in enumerate(lid_opts):
                cb.addItem(self.t(tkey), val)
                if val == cur_val:
                    sel = idx
            cb.setCurrentIndex(sel)
            return cb

        self.combo_lid_bat = make_lid_combo(lid_cur["battery"])
        self.combo_lid_ac = make_lid_combo(lid_cur["ac"])
        self.combo_lid_dock = make_lid_combo(lid_cur["docked"])

        for lbl_key, cb in [("lid_battery", self.combo_lid_bat), ("lid_ac", self.combo_lid_ac), ("lid_docked", self.combo_lid_dock)]:
            lb = QLabel(self.t(lbl_key))
            lb.setProperty("class", "Subtle")
            lid_row.addWidget(lb)
            lid_row.addWidget(cb, 1)
        ll.addLayout(lid_row)
        lay.addWidget(c_lid)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        btn_save_auto = QPushButton(self.t("auto_save"))
        btn_save_auto.setProperty("class", "PrimaryBtn")
        btn_save_auto.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save_auto.clicked.connect(self._on_save_automation)
        self.lbl_auto_status = QLabel("")
        self.lbl_auto_status.setProperty("class", "Subtle")
        foot.addWidget(btn_save_auto, 1)
        foot.addWidget(self.lbl_auto_status)
        lay.addLayout(foot)

        return page

    def _build_auto_profile_card(self, key: str, title: str, state_arg: str) -> QFrame:
        rules = self.cfg.get("automation", {}).get(key, {})
        card = self._make_card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(9, 8, 9, 8)
        cl.setSpacing(5)

        hdr = QHBoxLayout()
        lbl = QLabel(title)
        lbl.setProperty("class", "Title")
        btn_test = QPushButton(self.t("auto_test"))
        btn_test.setProperty("class", "IconSmall")
        btn_test.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_test.clicked.connect(lambda _=False, s=state_arg: self._on_apply_auto_profile(s))
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(btn_test)
        cl.addLayout(hdr)

        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)

        def make_combo(options: list[tuple[str, str]], cur_val: str) -> QComboBox:
            cb = QComboBox()
            sel = 0
            for idx, (val, label) in enumerate(options):
                cb.addItem(label, val)
                if val == cur_val:
                    sel = idx
            cb.setCurrentIndex(sel)
            return cb

        cb_bat = make_combo(
            [
                ("unchanged", self.t("unchanged")),
                ("eco", self.t("mode_eco", start=50, end=80)),
                ("normal", self.t("mode_normal", start=75, end=80)),
                ("travel", self.t("mode_travel", start=95, end=100)),
            ],
            str(rules.get("battery_mode", "unchanged")),
        )
        cb_cpu = make_combo(
            [
                ("unchanged", self.t("unchanged")),
                ("power-saver", self.t("cpu_eco_full")),
                ("balanced", self.t("cpu_bal_full")),
                ("performance", self.t("cpu_perf_full")),
            ],
            str(rules.get("power_profile", "unchanged")),
        )

        bri_row = QHBoxLayout()
        bri_row.setContentsMargins(0, 0, 0, 0)
        bri_row.setSpacing(4)
        chk_bri = QCheckBox("")
        chk_bri.setChecked(bool(rules.get("brightness_change", False)))
        spin_bri = QSpinBox()
        spin_bri.setRange(5, 100)
        spin_bri.setSuffix("%")
        spin_bri.setValue(int(rules.get("brightness", 50)))
        spin_bri.setEnabled(chk_bri.isChecked())
        chk_bri.toggled.connect(spin_bri.setEnabled)
        bri_row.addWidget(chk_bri)
        bri_row.addWidget(spin_bri, 1)
        bri_wrap = QWidget()
        bri_wrap.setLayout(bri_row)

        cb_hz = make_combo(
            [("unchanged", self.t("unchanged")), ("48", "48 Hz"), ("60", "60 Hz")],
            str(rules.get("refresh_rate", "unchanged")),
        )

        snd_row = QHBoxLayout()
        snd_row.setContentsMargins(0, 0, 0, 0)
        snd_row.setSpacing(4)
        cb_snd = make_combo(
            [
                ("unchanged", self.t("unchanged")),
                ("mute", self.t("auto_snd_mute")),
                ("unmute", self.t("auto_snd_unmute")),
                ("set_volume", self.t("auto_snd_vol")),
            ],
            str(rules.get("sound_action", "unchanged")),
        )
        spin_vol = QSpinBox()
        spin_vol.setRange(0, 100)
        spin_vol.setSuffix("%")
        spin_vol.setValue(int(rules.get("sound_volume", 50)))
        spin_vol.setVisible(cb_snd.currentData() == "set_volume")
        cb_snd.currentIndexChanged.connect(lambda _=0, c=cb_snd, s=spin_vol: s.setVisible(c.currentData() == "set_volume"))
        snd_row.addWidget(cb_snd, 1)
        snd_row.addWidget(spin_vol)
        snd_wrap = QWidget()
        snd_wrap.setLayout(snd_row)

        cb_wifi = make_combo([("unchanged", self.t("unchanged")), ("on", self.t("auto_on")), ("off", self.t("auto_off"))], str(rules.get("wifi", "unchanged")))
        cb_bt = make_combo([("unchanged", self.t("unchanged")), ("on", self.t("auto_on")), ("off", self.t("auto_off"))], str(rules.get("bluetooth", "unchanged")))

        rows = [
            (self.t("auto_lbl_bat"), cb_bat),
            (self.t("auto_lbl_cpu"), cb_cpu),
            (self.t("auto_lbl_screen"), bri_wrap),
            (self.t("auto_lbl_hz"), cb_hz),
            (self.t("auto_lbl_sound"), snd_wrap),
            (self.t("auto_lbl_wifi"), cb_wifi),
            (self.t("auto_lbl_bt"), cb_bt),
        ]
        for r_idx, (r_lbl, widget) in enumerate(rows):
            ql = QLabel(r_lbl)
            ql.setProperty("class", "Subtle")
            grid.addWidget(ql, r_idx, 0)
            grid.addWidget(widget, r_idx, 1)
        cl.addLayout(grid)

        self.auto_widgets[key] = {
            "battery_mode": cb_bat,
            "power_profile": cb_cpu,
            "brightness_change": chk_bri,
            "brightness": spin_bri,
            "refresh_rate": cb_hz,
            "sound_action": cb_snd,
            "sound_volume": spin_vol,
            "wifi": cb_wifi,
            "bluetooth": cb_bt,
        }
        return card

    def _on_bt_dev_combo_changed(self) -> None:
        mac = self.combo_bt_dev.currentData()
        if not mac:
            self.combo_bt_dev_rule.setEnabled(False)
            return
        self.combo_bt_dev_rule.setEnabled(True)
        val = self._bt_per_device_draft.get(mac, "default")
        idx = self.combo_bt_dev_rule.findData(val)
        self.combo_bt_dev_rule.blockSignals(True)
        self.combo_bt_dev_rule.setCurrentIndex(idx if idx >= 0 else 0)
        self.combo_bt_dev_rule.blockSignals(False)

    def _on_bt_dev_rule_changed(self) -> None:
        mac = self.combo_bt_dev.currentData()
        if not mac:
            return
        rule = self.combo_bt_dev_rule.currentData()
        if rule == "default":
            self._bt_per_device_draft.pop(mac, None)
        else:
            self._bt_per_device_draft[mac] = rule

    def _collect_automation_cfg(self) -> None:
        auto = self.cfg.setdefault("automation", {})
        auto["enabled"] = self.chk_auto_enabled.isChecked()
        auto["notify"] = self.chk_auto_notify.isChecked()
        auto["apply_on_startup"] = self.chk_auto_startup.isChecked()
        for key, w in self.auto_widgets.items():
            auto[key] = {
                "battery_mode": w["battery_mode"].currentData(),
                "power_profile": w["power_profile"].currentData(),
                "brightness_change": w["brightness_change"].isChecked(),
                "brightness": int(w["brightness"].value()),
                "refresh_rate": w["refresh_rate"].currentData(),
                "sound_action": w["sound_action"].currentData(),
                "sound_volume": int(w["sound_volume"].value()),
                "wifi": w["wifi"].currentData(),
                "bluetooth": w["bluetooth"].currentData(),
            }
        auto["on_bt_audio"] = {
            "enabled": self.chk_bt_auto.isChecked(),
            "default_profile": self.combo_bt_default.currentData(),
            "auto_switch_sink": self.chk_bt_sw_sink.isChecked(),
            "auto_switch_source": self.chk_bt_sw_src.isChecked(),
            "mic_volume_change": self.chk_bt_mic_vol.isChecked(),
            "mic_volume": int(self.spin_bt_mic_vol.value()),
            "per_device": dict(self._bt_per_device_draft),
        }

    def _on_apply_bt_auto(self) -> None:
        self._collect_automation_cfg()
        tm.save_config(self.cfg)
        self._run_bg(lambda: tm.apply_bt_audio_automation(None, cfg=self.cfg), 600)
        self.lbl_auto_status.setText(self.t("auto_bt_applied"))
        QTimer.singleShot(2500, lambda: self.lbl_auto_status.setText(""))

    def _on_apply_lid_policy(self) -> None:
        b = str(self.combo_lid_bat.currentData())
        a = str(self.combo_lid_ac.currentData())
        d = str(self.combo_lid_dock.currentData())

        def do_lid() -> None:
            ok, err = tm.set_lid_policy(b, a, d)
            if ok:
                tm.send_notification(self.t("lid_title"), self.t("lid_applied"), icon="", sync_id="9920")
            else:
                tm.send_notification(self.t("lid_title"), f"{self.t('lid_err')} ({err})", icon="", sync_id="9920")

        self._run_bg(do_lid, 300)
        self.lbl_auto_status.setText(self.t("lid_applied"))
        QTimer.singleShot(2500, lambda: self.lbl_auto_status.setText(""))

    def _on_power_action(self, action: str, tkey: str, confirm: bool) -> None:
        if confirm:
            label = self.t(tkey).split(" ", 1)[-1].lower()
            ans = QMessageBox.question(
                self,
                self.t("pwr_confirm_title"),
                self.t("pwr_confirm_body", action=label),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        self.close()
        tm.power_action(action)

    def _on_save_automation(self) -> None:
        self._collect_automation_cfg()
        tm.save_config(self.cfg)
        self.lbl_auto_status.setText(self.t("saved"))
        QTimer.singleShot(3000, lambda: self.lbl_auto_status.setText(""))

    def _on_apply_auto_profile(self, state: str | None) -> None:
        self._collect_automation_cfg()
        tm.save_config(self.cfg)
        self._run_bg(lambda: tm.apply_automation_profile(state, cfg=self.cfg), 450)
        self.lbl_auto_status.setText(self.t("applied"))
        QTimer.singleShot(2500, lambda: self.lbl_auto_status.setText(""))

    # ------------------------------------------------------------------
    # TAB 4 : PARAMÈTRES WAYBAR & LANGUE (COMPACT, ZÉRO SCROLLBAR)
    # ------------------------------------------------------------------
    def _build_settings_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        c_items = self._make_card()
        il = QVBoxLayout(c_items)
        il.setContentsMargins(10, 8, 10, 8)
        il.setSpacing(6)
        t_items = QLabel(self.t("cfg_items_title"))
        t_items.setProperty("class", "Title")
        il.addWidget(t_items)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        self.chk_items: dict[str, QCheckBox] = {}
        labels = [
            ("wifi", "cfg_item_wifi"),
            ("bluetooth", "cfg_item_bt"),
            ("brightness", "cfg_item_bri"),
            ("volume", "cfg_item_vol"),
            ("cpu", "cfg_item_cpu"),
            ("cpu_temp", "cfg_item_temp"),
            ("ram", "cfg_item_ram"),
            ("fan", "cfg_item_fan"),
            ("power_profile", "cfg_item_pprof"),
            ("battery", "cfg_item_bat"),
            ("cc_icon", "cfg_item_cc"),
        ]
        items_cfg = self.cfg.get("bar_items", {})
        for idx, (key, tkey) in enumerate(labels):
            cb = QCheckBox(self.t(tkey))
            cb.setChecked(bool(items_cfg.get(key, True)))
            grid.addWidget(cb, idx // 3, idx % 3)
            self.chk_items[key] = cb
        il.addLayout(grid)
        lay.addWidget(c_items)

        c_opt = self._make_card()
        ol = QGridLayout(c_opt)
        ol.setContentsMargins(10, 8, 10, 8)
        ol.setHorizontalSpacing(10)
        ol.setVerticalSpacing(6)

        self.chk_compact = QCheckBox(self.t("cfg_compact"))
        self.chk_compact.setChecked(bool(self.cfg.get("compact_mode", False)))
        self.chk_hide_fan = QCheckBox(self.t("cfg_hide_fan"))
        self.chk_hide_fan.setChecked(bool(self.cfg.get("hide_fan_when_zero", True)))
        self.chk_autoclose = QCheckBox(self.t("cfg_autoclose"))
        self.chk_autoclose.setChecked(bool(self.cfg.get("auto_close_on_blur", True)))
        self.chk_unified = QCheckBox(self.t("cfg_unified"))
        self.chk_unified.setChecked(bool(self.cfg.get("unified_waybar", True)))

        ol.addWidget(self.chk_compact, 0, 0)
        ol.addWidget(self.chk_hide_fan, 0, 1)
        ol.addWidget(self.chk_autoclose, 1, 0)
        ol.addWidget(self.chk_unified, 1, 1)

        row_scroll = QHBoxLayout()
        row_scroll.addWidget(QLabel(self.t("cfg_scroll")))
        self.combo_scroll = QComboBox()
        self.combo_scroll.addItems([self.t("cfg_scroll_vol"), self.t("cfg_scroll_bri")])
        self.combo_scroll.setCurrentIndex(1 if self.cfg.get("scroll_action") == "brightness" else 0)
        row_scroll.addWidget(self.combo_scroll, 1)
        ol.addLayout(row_scroll, 2, 0)

        row_int = QHBoxLayout()
        row_int.addWidget(QLabel(self.t("cfg_refresh")))
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(2, 30)
        self.spin_interval.setValue(int(self.cfg.get("refresh_interval", 3)))
        row_int.addWidget(self.spin_interval, 1)
        ol.addLayout(row_int, 2, 1)

        row_lang = QHBoxLayout()
        row_lang.addWidget(QLabel(self.t("cfg_lang")))
        self.combo_lang = QComboBox()
        cur_lang_cfg = str(self.cfg.get("language", "auto"))
        for code, lbl in i18n.SUPPORTED_LANGS:
            self.combo_lang.addItem(lbl, code)
        idx_l = self.combo_lang.findData(cur_lang_cfg)
        self.combo_lang.setCurrentIndex(idx_l if idx_l >= 0 else 0)
        row_lang.addWidget(self.combo_lang, 1)
        ol.addLayout(row_lang, 3, 0)

        row_notif = QHBoxLayout()
        row_notif.setSpacing(4)
        row_notif.addWidget(QLabel(self.t("cfg_notif_mode")))
        self.combo_notif = QComboBox()
        for val, tkey in [
            ("auto", "cfg_notif_auto"),
            ("builtin", "cfg_notif_builtin"),
            ("system", "cfg_notif_system"),
            ("off", "cfg_notif_off"),
        ]:
            self.combo_notif.addItem(self.t(tkey), val)
        idx_n = self.combo_notif.findData(str(self.cfg.get("notifications_mode", "auto")))
        self.combo_notif.setCurrentIndex(idx_n if idx_n >= 0 else 0)
        btn_test_notif = QPushButton(self.t("cfg_notif_test"))
        btn_test_notif.setProperty("class", "IconSmall")
        btn_test_notif.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_test_notif.clicked.connect(self._on_test_notification)
        row_notif.addWidget(self.combo_notif, 1)
        row_notif.addWidget(btn_test_notif)
        ol.addLayout(row_notif, 3, 1)

        row_caff = QHBoxLayout()
        row_caff.addWidget(QLabel(self.t("cfg_caffeine_dur")))
        self.combo_caff_dur = QComboBox()
        cur_caff_m = int(self.cfg.get("caffeine_duration_min", 0))
        for mins in tm.CAFFEINE_SLOTS_MIN:
            lbl = self.t("caffeine_inf") if mins == 0 else f"{mins} min"
            self.combo_caff_dur.addItem(lbl, mins)
        idx_c = self.combo_caff_dur.findData(cur_caff_m)
        self.combo_caff_dur.setCurrentIndex(idx_c if idx_c >= 0 else len(tm.CAFFEINE_SLOTS_MIN) - 1)
        row_caff.addWidget(self.combo_caff_dur, 1)
        ol.addLayout(row_caff, 4, 0)

        self.chk_pomodoro = QCheckBox(self.t("cfg_pomodoro"))
        self.chk_pomodoro.setChecked(bool(self.cfg.get("pomodoro_enabled", False)))
        ol.addWidget(self.chk_pomodoro, 4, 1)

        row_disp_tool = QHBoxLayout()
        row_disp_tool.addWidget(QLabel(self.t("cfg_display_tool")))
        self.combo_display_tool = QComboBox()
        for val, tkey in [
            ("auto", "cfg_display_auto"),
            ("wdisplays", "cfg_display_wdisplays"),
            ("lxqt-config-monitor", "cfg_display_lxqt"),
        ]:
            self.combo_display_tool.addItem(self.t(tkey), val)
        idx_dt = self.combo_display_tool.findData(str(self.cfg.get("display_tool", "auto")))
        self.combo_display_tool.setCurrentIndex(idx_dt if idx_dt >= 0 else 0)
        row_disp_tool.addWidget(self.combo_display_tool, 1)
        ol.addLayout(row_disp_tool, 5, 0, 1, 2)
        lay.addWidget(c_opt)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.btn_save_cfg = QPushButton(self.t("cfg_save"))
        self.btn_save_cfg.setProperty("class", "PrimaryBtn")
        self.btn_save_cfg.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_cfg.clicked.connect(self._on_save_settings)
        self.lbl_save_status = QLabel("")
        self.lbl_save_status.setProperty("class", "Subtle")
        foot.addWidget(self.btn_save_cfg, 1)
        foot.addWidget(self.lbl_save_status)
        lay.addLayout(foot)

        return page

    # ------------------------------------------------------------------
    # TAB 5 : DÉVELOPPEUR, VERSION / BUILD & MANUEL D'UTILISATION
    # ------------------------------------------------------------------
    def _build_about_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        meta = tm.get_runtime_meta(lang=self.lang)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        c_ver = self._make_card()
        vl = QVBoxLayout(c_ver)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(4)
        t_ver = QLabel(f"  {meta['name']}")
        t_ver.setProperty("class", "Title")
        lbl_ver = QLabel(
            self.t(
                "about_ver",
                ver=meta["version"],
                build=meta["build"],
                dev=meta["developer"],
                os=meta["os"],
                kernel=meta["kernel"],
                py=meta["python"],
                qt=PYQT_VERSION_STR,
                comp=meta["compositor"],
                wb=meta["waybar"],
            )
        )
        lbl_ver.setProperty("class", "Subtle")
        lbl_ver.setWordWrap(True)
        vl.addWidget(t_ver)
        vl.addWidget(lbl_ver)
        self.lbl_upd_status = QLabel("")
        self.lbl_upd_status.setProperty("class", "Subtle")
        self.lbl_upd_status.setWordWrap(True)
        vl.addWidget(self.lbl_upd_status)
        upd_col = QVBoxLayout()
        upd_col.setSpacing(6)
        self.btn_upd_check = QPushButton(self.t("upd_btn_check"))
        self.btn_upd_check.setProperty("class", "IconSmall")
        self.btn_upd_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_upd_check.setMaximumWidth(180)
        self.btn_upd_check.clicked.connect(self._on_check_updates)
        self.btn_upd_install = QPushButton("")
        self.btn_upd_install.setProperty("class", "IconSmall")
        self.btn_upd_install.setStyleSheet("background-color:#ff453a; color:#ffffff; font-weight:600;")
        self.btn_upd_install.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_upd_install.setMaximumWidth(180)
        self.btn_upd_install.clicked.connect(self._on_install_update)
        self.btn_upd_install.setVisible(False)
        self.combo_upd_freq = QComboBox()
        self.combo_upd_freq.setMaximumWidth(180)
        for key, lbl_key in (
            ("daily", "upd_freq_daily"),
            ("weekly", "upd_freq_weekly"),
            ("monthly", "upd_freq_monthly"),
        ):
            self.combo_upd_freq.addItem(self.t(lbl_key), key)
        cur_freq = str(self.cfg.get("update_check_interval", "daily"))
        idx_freq = self.combo_upd_freq.findData(cur_freq)
        self.combo_upd_freq.setCurrentIndex(idx_freq if idx_freq >= 0 else 0)
        self.combo_upd_freq.currentIndexChanged.connect(self._on_update_freq_changed)
        self.combo_upd_channel = QComboBox()
        self.combo_upd_channel.setMaximumWidth(180)
        for key, lbl_key in (
            ("production", "upd_channel_prod"),
            ("beta", "upd_channel_beta"),
        ):
            self.combo_upd_channel.addItem(self.t(lbl_key), key)
        cur_ch = updater.normalize_channel(self.cfg.get("update_channel", "production"))
        idx_ch = self.combo_upd_channel.findData(cur_ch)
        self.combo_upd_channel.setCurrentIndex(idx_ch if idx_ch >= 0 else 0)
        self.combo_upd_channel.currentIndexChanged.connect(self._on_update_channel_changed)
        upd_col.addWidget(self.combo_upd_freq)
        upd_col.addWidget(self.combo_upd_channel)
        upd_col.addWidget(self.btn_upd_check)
        upd_col.addWidget(self.btn_upd_install)
        vl.addLayout(upd_col)
        self._apply_update_status(self._latest_update_info)
        vl.addStretch()
        top_row.addWidget(c_ver, 1)

        c_dev = self._make_card()
        dl = QVBoxLayout(c_dev)
        dl.setContentsMargins(10, 8, 10, 8)
        dl.setSpacing(5)
        t_dev = QLabel(self.t("about_dev_title"))
        t_dev.setProperty("class", "Title")
        auto_dot = (
            f'<span style="color:#30d158;">● {self.t("about_active")}</span>'
            if meta["automator"] == "active"
            else f'<span style="color:#ff9f0a;">○ {meta["automator"]}</span>'
        )
        lbl_dev = QLabel(
            f"{self.t('about_daemon')} : {auto_dot}<br>"
            f"{self.t('about_code')} : <span style='font-family:monospace;'>~/.local/share/control-center-plugin/</span><br>"
            f"{self.t('about_config')} : <span style='font-family:monospace;'>~/.config/control-center-plugin/</span><br>"
            f"{self.t('battery')} : <span style='font-family:monospace;'>/usr/local/bin/dell-battery-mode</span>"
        )
        lbl_dev.setProperty("class", "Subtle")
        lbl_dev.setWordWrap(True)
        dl.addWidget(t_dev)
        dl.addWidget(lbl_dev)

        dev_grid = QGridLayout()
        dev_grid.setSpacing(5)
        dev_actions = [
            (self.t("about_btn_src"), lambda: self._launch(["pcmanfm-qt", meta["app_dir"]])),
            (self.t("about_btn_cfg"), lambda: self._launch(["qterminal", "-e", "nano", meta["config_file"]])),
            (self.t("about_btn_reload"), lambda: tm.refresh_waybar(reload_config=True)),
            (self.t("about_btn_logs"), lambda: self._launch(["qterminal", "-e", "journalctl", "--user", "-u", "macos-cc-automator", "-n", "40", "-f"])),
        ]
        for idx, (label, fn) in enumerate(dev_actions):
            b = QPushButton(label)
            b.setProperty("class", "IconSmall")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, f=fn: f())
            dev_grid.addWidget(b, idx // 2, idx % 2)
        dl.addLayout(dev_grid)
        top_row.addWidget(c_dev, 1)
        lay.addLayout(top_row)

        c_man = self._make_card()
        ml = QVBoxLayout(c_man)
        ml.setContentsMargins(10, 8, 10, 8)
        ml.setSpacing(5)
        t_man = QLabel(self.t("about_manual_title"))
        t_man.setProperty("class", "Title")
        ml.addWidget(t_man)

        man_row = QHBoxLayout()
        man_row.setSpacing(10)

        lbl_left = QLabel(self.t("about_manual_left"))
        lbl_left.setProperty("class", "Subtle")
        lbl_left.setWordWrap(True)

        lbl_right = QLabel(self.t("about_manual_right"))
        lbl_right.setProperty("class", "Subtle")
        lbl_right.setWordWrap(True)

        man_row.addWidget(lbl_left, 1)
        man_row.addWidget(lbl_right, 1)
        ml.addLayout(man_row)
        lay.addWidget(c_man)

        return page

    # ------------------------------------------------------------------
    # HELPERS UI & EVENTS
    # ------------------------------------------------------------------
    @staticmethod
    def _make_card() -> QFrame:
        f = QFrame()
        f.setProperty("class", "Card")
        return f

    def switch_tab(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.tab_btns):
            b.setProperty("active", "true" if i == idx else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self._fit_height()
        if idx == 1:
            self.trigger_refresh(detailed=True)

    def closeEvent(self, event) -> None:
        if self._resident and not self._force_quit:
            # Mode résident : masque simplement la fenêtre pour une réouverture instantanée (< 10 ms)
            self.timer.stop()
            self.hide()
            event.ignore()
            return
        self._closing = True
        self.timer.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)
        super().closeEvent(event)

    def present_tab(self, tab_idx: int) -> None:
        self.switch_tab(tab_idx)
        self.timer.start()
        self.show()
        self.raise_()
        self.activateWindow()
        self.trigger_refresh(detailed=(tab_idx == 1))

    def toggle_visible(self) -> None:
        if self.isVisible():
            self.hide()
            self.timer.stop()
        else:
            self.present_tab(0)

    def keyPressEvent(self, event: QKeyEvent | None) -> None:
        if event and event.key() == Qt.Key.Key_Escape:
            open_cbs = [cb for cb in self.findChildren(QComboBox) if cb.is_popup_open()]
            if open_cbs:
                for cb in open_cbs:
                    cb.hidePopup()
                return
            self.close()
        else:
            super().keyPressEvent(event)

    def showEvent(self, event) -> None:
        self._was_active = False
        self._shown_at = time.monotonic()
        super().showEvent(event)

    def changeEvent(self, event: QEvent | None) -> None:
        if event and event.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowDeactivate):
            if self.isActiveWindow():
                self._was_active = True
            elif self._was_active and self.cfg.get("auto_close_on_blur", True):
                QTimer.singleShot(180, self._close_if_inactive)
        super().changeEvent(event)

    def _on_app_state_changed(self, state: Qt.ApplicationState) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            if self.isVisible():
                self._was_active = True
            return
        if self._was_active and self.cfg.get("auto_close_on_blur", True):
            QTimer.singleShot(180, self._close_if_inactive)

    def _close_if_inactive(self) -> None:
        if not self.isVisible() or not self.cfg.get("auto_close_on_blur", True):
            return
        if not self._was_active:
            return
        if time.monotonic() - self._shown_at < 0.35:
            return
        if self._slider_dragging:
            return
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return
        if any(cb.is_popup_open() or cb.view().isVisible() for cb in self.findChildren(QComboBox)):
            return
        if QApplication.activeWindow() is not None or self.isActiveWindow():
            return
        self.close()

    def _on_update_freq_changed(self) -> None:
        freq = str(self.combo_upd_freq.currentData() or "daily")
        self.cfg["update_check_interval"] = freq
        tm.save_config(self.cfg)

    def _on_update_channel_changed(self) -> None:
        ch = updater.normalize_channel(self.combo_upd_channel.currentData())
        self.cfg["update_channel"] = ch
        tm.save_config(self.cfg)
        updater.clear_update_cache()
        self._on_check_updates()

    def _on_check_updates(self) -> None:
        ch = updater.normalize_channel(self.cfg.get("update_channel", "production"))
        self.lbl_upd_status.setText(self.t("upd_checking"))
        self.btn_upd_check.setEnabled(False)

        def _work() -> None:
            res = updater.check_for_updates(tm.APP_VERSION, tm.APP_BUILD, force=True, channel=ch)
            tm.refresh_waybar()
            self.update_status_ready.emit(res)

        self._pool.submit(_work)

    def _apply_update_status(self, res: dict[str, Any]) -> None:
        self._latest_update_info = dict(res)
        self.btn_upd_check.setEnabled(True)
        cur_lbl = updater.format_ver_build(tm.APP_VERSION, tm.APP_BUILD)
        if res.get("update_available"):
            latest = str(res.get("latest", ""))
            latest_build = str(res.get("latest_build", ""))
            lat_lbl = updater.format_ver_build(latest, latest_build)
            self.lbl_upd_status.setText(
                f'<span style="color:#ff453a; font-weight:600;">⬆ {self.t("upd_available", cur=cur_lbl, latest=lat_lbl)}</span>'
            )
            self.btn_upd_install.setText(self.t("upd_btn_install", ver=latest))
            self.btn_upd_install.setVisible(True)
        elif res.get("error"):
            self.lbl_upd_status.setText(self.t("upd_error", err=str(res["error"])[:80]))
            self.btn_upd_install.setVisible(False)
        else:
            self.lbl_upd_status.setText(self.t("upd_up_to_date", ver=cur_lbl))
            self.btn_upd_install.setVisible(False)

    def _on_install_update(self) -> None:
        info = self._latest_update_info
        latest = str(info.get("latest", ""))
        latest_build = str(info.get("latest_build", ""))
        tag = str(info.get("tag", f"v{latest}"))
        if not info.get("update_available") or not latest:
            return
        cur_lbl = updater.format_ver_build(tm.APP_VERSION, tm.APP_BUILD)
        lat_lbl = updater.format_ver_build(latest, latest_build)
        reply = QMessageBox.question(
            self,
            self.t("upd_confirm_title"),
            self.t("upd_confirm_body", cur=cur_lbl, latest=lat_lbl),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.btn_upd_check.setEnabled(False)
        self.btn_upd_install.setEnabled(False)
        self.lbl_upd_status.setText(self.t("upd_checking"))

        ch = updater.normalize_channel(info.get("channel") or self.cfg.get("update_channel", "production"))

        def _work() -> None:
            ok, msg = updater.install_update(tag, channel=ch)
            self.update_install_done.emit(ok, msg)

        self._pool.submit(_work)

    def _on_update_install_done(self, ok: bool, msg: str) -> None:
        self.btn_upd_check.setEnabled(True)
        self.btn_upd_install.setEnabled(True)
        if not ok:
            self.lbl_upd_status.setText(
                f'<span style="color:#ff453a;">{self.t("upd_error", err=msg[:100])}</span>'
            )
            return
        latest = str(self._latest_update_info.get("latest", tm.APP_VERSION))
        self.lbl_upd_status.setText(
            f'<span style="color:#30d158; font-weight:600;">{self.t("upd_done", ver=latest)}</span>'
        )
        tm.refresh_waybar(reload_config=True)
        # Redémarre le démon UI sur la nouvelle version
        args = [sys.executable, str(Path(__file__).resolve()), "--daemon"]
        subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self._force_quit = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _launch(self, cmd: list[str]) -> None:
        if shutil.which(cmd[0]) or os.path.exists(cmd[0]):
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _launch_display_tool(self) -> None:
        tool = tm.resolve_display_tool(self.cfg)
        if tool:
            self._launch([tool])

    def _run_bg(self, fn, after_delay_ms: int = 350) -> None:
        def runner():
            fn()
            QTimer.singleShot(after_delay_ms, lambda: self.trigger_refresh(detailed=(self.stack.currentIndex() == 1)))
        threading.Thread(target=runner, daemon=True).start()

    # ------------------------------------------------------------------
    # REFRESH ASYNCHRONE
    # ------------------------------------------------------------------
    def trigger_refresh(self, detailed: bool = False, rescan_wifi: bool = False) -> None:
        if self._busy_refresh or self._closing:
            return
        self._busy_refresh = True
        tab_idx = self.stack.currentIndex()
        need_det = detailed or (tab_idx == 1)
        need_control = detailed or (tab_idx == 0)
        need_audio_lists = need_control or (tab_idx == self._power_page_idx)

        def worker() -> None:
            try:
                pool = self._pool
                f_wifi = pool.submit(tm.get_wifi_stats, self._wifi_expanded, rescan_wifi)
                f_bt = pool.submit(tm.get_bluetooth_stats, self._bt_expanded)
                f_aud = pool.submit(tm.get_audio_stats, need_audio_lists, need_audio_lists, need_audio_lists)
                f_pprof = pool.submit(tm.get_power_profile)
                f_th = pool.submit(tm.get_thermal_and_fan, self.lang)
                f_bat = pool.submit(tm.get_battery_stats, self.lang)
                f_disp = pool.submit(tm.get_display_info, self.lang) if need_control else None
                f_media = pool.submit(tm.get_media_status) if need_control else None

                data: dict[str, Any] = {
                    "brightness": tm.get_brightness(),
                    "cpu": tm.get_cpu_stats(),
                    "ram": tm.get_ram_stats(),
                    "dnd": tm.is_dnd_enabled(),
                    "caffeine": tm.get_caffeine_status(),
                    "pomodoro": tm.get_pomodoro_status(notify_transition=False),
                    "night": tm.get_night_light_status(),
                }
                if need_det:
                    data["disk"] = tm.get_disk_stats()
                    data["procs"] = tm.get_top_processes(limit=5)

                data["wifi"] = f_wifi.result()
                data["bt"] = f_bt.result()
                data["audio"] = f_aud.result()
                data["power_profile"] = f_pprof.result()
                data["thermal"] = f_th.result()
                data["battery"] = f_bat.result()
                if f_disp is not None:
                    data["display"] = f_disp.result()
                if f_media is not None:
                    data["media"] = f_media.result()

                if not self._closing:
                    self.telemetry_ready.emit(data)
            finally:
                self._busy_refresh = False

        threading.Thread(target=worker, daemon=True).start()

    def _apply_telemetry(self, d: dict[str, Any]) -> None:
        wifi = d["wifi"]
        self._set_prop(self.btn_wifi, "active", "true" if wifi["enabled"] else "false")
        if not wifi["enabled"]:
            self.lbl_wifi_sub.setText(self.t("disabled"))
        elif wifi["connected"]:
            self.lbl_wifi_sub.setText(f"{wifi['ssid']} ({wifi['signal']}%)")
        else:
            self.lbl_wifi_sub.setText(self.t("disconnected"))
        if self._wifi_expanded:
            self._populate_wifi_list(wifi)

        bt = d["bt"]
        self._set_prop(self.btn_bt, "active", "true" if bt["powered"] else "false")
        if not bt["powered"]:
            self.lbl_bt_sub.setText(self.t("disabled"))
        elif bt["connected"]:
            self.lbl_bt_sub.setText(bt["connected_names"][0])
        else:
            self.lbl_bt_sub.setText(self.t("enabled"))
        if self._bt_expanded:
            self._populate_bt_list(bt)

        bri = d["brightness"]
        if bri["available"]:
            self._update_bri_visuals(bri["pct"])
            if not self._slider_dragging:
                self.slider_bri.blockSignals(True)
                self.slider_bri.setValue(bri["pct"])
                self.slider_bri.blockSignals(False)
        else:
            self.lbl_bri_pct.setText("N/A")
            self.slider_bri.setEnabled(False)

        if "display" in d:
            disp = d["display"]
            edp_hz = disp.get("edp_hz") or "60"
            self.btn_hz.setText(f"{edp_hz} Hz")
            self._current_hz = edp_hz
            outs = disp.get("outputs", [])
            self._disp_outputs = outs
            if not self.combo_disp_out.view().isVisible() and not self.combo_disp_mode.view().isVisible():
                out_names = [o["name"] for o in outs]
                if not self._disp_selected_out or self._disp_selected_out not in out_names:
                    self._disp_selected_out = "eDP-1" if "eDP-1" in out_names else (out_names[0] if out_names else "")
                cur_combo_names = [self.combo_disp_out.itemData(i) for i in range(self.combo_disp_out.count())]
                if cur_combo_names != out_names:
                    self.combo_disp_out.blockSignals(True)
                    self.combo_disp_out.clear()
                    for o in outs:
                        self.combo_disp_out.addItem(f"  {o['label']}", o["name"])
                    idx_o = self.combo_disp_out.findData(self._disp_selected_out)
                    self.combo_disp_out.setCurrentIndex(idx_o if idx_o >= 0 else 0)
                    self.combo_disp_out.blockSignals(False)
                self._populate_disp_modes_for(self._disp_selected_out)

        aud = d["audio"]
        self._aud_muted = bool(aud["muted"])
        self._mic_muted = bool(aud["mic_muted"])
        self._update_vol_visuals(aud["volume"], self._aud_muted)
        self._update_mic_visuals(aud.get("mic_volume", 100), self._mic_muted)

        if not self._slider_dragging:
            self.slider_vol.blockSignals(True)
            self.slider_vol.setValue(min(120, aud["volume"]))
            self.slider_vol.blockSignals(False)
            self.slider_mic.blockSignals(True)
            self.slider_mic.setValue(min(150, aud.get("mic_volume", 100)))
            self.slider_mic.blockSignals(False)

        if not self.combo_sinks.view().isVisible():
            sinks = aud.get("sinks", [])
            new_names = [s["name"] for s in sinks]
            if new_names != self._sink_map:
                self.combo_sinks.blockSignals(True)
                self.combo_sinks.clear()
                self._sink_map = new_names
                active_idx = 0
                for idx, s in enumerate(sinks):
                    self.combo_sinks.addItem(f"  {s['desc']}")
                    if s["active"]:
                        active_idx = idx
                self.combo_sinks.setCurrentIndex(active_idx)
                self.combo_sinks.blockSignals(False)

        if not self.combo_sources.view().isVisible():
            sources = aud.get("sources", [])
            new_src_names = [s["name"] for s in sources]
            if new_src_names != self._source_map:
                self.combo_sources.blockSignals(True)
                self.combo_sources.clear()
                self._source_map = new_src_names
                active_idx = 0
                for idx, s in enumerate(sources):
                    self.combo_sources.addItem(f"  {s['desc']}")
                    if s["active"]:
                        active_idx = idx
                self.combo_sources.setCurrentIndex(active_idx)
                self.combo_sources.blockSignals(False)

        bt_cards = aud.get("bt_cards", [])
        self._bt_cards_list = bt_cards
        if bt_cards:
            if not self._active_bt_card or not any(c["name"] == self._active_bt_card for c in bt_cards):
                self._active_bt_card = bt_cards[0]["name"]
            card = next((c for c in bt_cards if c["name"] == self._active_bt_card), bt_cards[0])
            self._active_bt_card = card["name"]

            multi = len(bt_cards) > 1
            self.lbl_bt_card_name.setVisible(not multi)
            self.combo_bt_cards.setVisible(multi)
            if multi and not self.combo_bt_cards.view().isVisible():
                self.combo_bt_cards.blockSignals(True)
                self.combo_bt_cards.clear()
                for c in bt_cards:
                    self.combo_bt_cards.addItem(f"  {c['desc']}", c["name"])
                idx_c = self.combo_bt_cards.findData(self._active_bt_card)
                self.combo_bt_cards.setCurrentIndex(idx_c if idx_c >= 0 else 0)
                self.combo_bt_cards.blockSignals(False)

            bat_match = next(
                (dv.get("battery") for dv in bt.get("connected_devices", []) if dv.get("mac", "").upper() == card.get("mac", "").upper()),
                None,
            )
            bat_suffix = f" ({bat_match}%)" if bat_match is not None else ""
            self.lbl_bt_card_name.setText(f"  {card['desc']}{bat_suffix}")
            self._set_prop(self.btn_bt_a2dp, "state", "normal" if card["mode"] == "a2dp" else "")
            self._set_prop(self.btn_bt_hfp, "state", "eco" if card["mode"] == "hfp" else "")
            self.btn_bt_a2dp.setEnabled(bool(card.get("best_a2dp")))
            self.btn_bt_hfp.setEnabled(bool(card.get("best_hfp")))
            self.bt_prof_card.setVisible(True)
        else:
            self._active_bt_card = ""
            self.bt_prof_card.setVisible(False)

        # DND, Caffeine, Pomodoro & Mode Nuit
        dnd_on = bool(d.get("dnd", False))
        self._set_prop(self.btn_dnd, "state", "travel" if dnd_on else "")
        caff = d.get("caffeine", {})
        caff_on = bool(caff.get("active", False)) if isinstance(caff, dict) else bool(caff)
        if caff_on and isinstance(caff, dict):
            suf = "∞" if caff.get("infinite") else f"{caff.get('remaining_min')}m"
            self.btn_caffeine.setText(f" {self.t('caffeine')} ({suf})")
        else:
            self.btn_caffeine.setText(f"  {self.t('caffeine')}")
        self._set_prop(self.btn_caffeine, "state", "travel" if caff_on else "")

        pomo = d.get("pomodoro", {})
        if pomo.get("enabled"):
            mm, ss = divmod(max(0, int(pomo.get("remaining_s", 1500))), 60)
            ph_lbl = self.t("pomo_focus") if pomo.get("phase") == "focus" else (self.t("pomo_long") if pomo.get("phase") == "long" else self.t("pomo_break"))
            self.lbl_pomo_phase.setText(f"  {ph_lbl} (#{pomo.get('completed', 0)})")
            self.lbl_pomo_time.setText(f"{mm:02d}:{ss:02d}")
            self.btn_pomo_toggle.setText(self.t("pomo_pause") if pomo.get("running") else self.t("pomo_start"))
            self.pomo_card.setVisible(True)
        else:
            self.pomo_card.setVisible(False)
        night = d.get("night", {})
        if night.get("available"):
            self.btn_night.setEnabled(True)
            self.btn_night.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_night.setToolTip(self.t("tip_night"))
            self._set_prop(self.btn_night, "state", "travel" if night.get("active") else "")
        else:
            self.btn_night.setEnabled(False)
            self.btn_night.setCursor(Qt.CursorShape.ForbiddenCursor)
            self.btn_night.setToolTip(self.t("night_missing"))
            self._set_prop(self.btn_night, "state", "")

        # Média MPRIS
        media = d.get("media", {})
        if media.get("active"):
            m_txt = media.get("title") or self.t("media_none")
            if media.get("artist"):
                m_txt = f"{media['artist']} — {m_txt}"
            self.lbl_media_title.setText(f"  {m_txt[:46]}")
            self.btn_m_play.setText("" if media.get("status") == "Playing" else "")
            self.media_card.setVisible(True)
        else:
            self.media_card.setVisible(False)

        pprof = d["power_profile"]
        p_states = {"power-saver": "eco", "balanced": "normal", "performance": "travel"}
        for key, btn in self.btn_pprof.items():
            self._set_prop(btn, "state", p_states[key] if key == pprof else "")

        bat = d["battery"]
        if bat.get("present"):
            thresh_ok = bool(bat.get("thresholds_supported", True))
            for key, btn in self.btn_bmode.items():
                btn.setEnabled(thresh_ok)
                if thresh_ok:
                    btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn.setToolTip({"eco": "50% – 80%", "normal": "75% – 80%", "travel": "95% – 100%"}[key])
                    self._set_prop(btn, "state", key if key == bat["mode"] else "")
                else:
                    btn.setCursor(Qt.CursorShape.ForbiddenCursor)
                    btn.setToolTip(self.t("bat_thresh_unsupported"))
                    self._set_prop(btn, "state", "")

            t_str = f" • {bat['time_str']}" if bat["time_str"] else ""
            self.lbl_bat_main.setText(f"{bat['state_icon']} {bat['level_icon']}  {bat['capacity']}% — {bat['status_fr']}")
            temp_s = f" • {bat['temp_c']}°C" if bat["temp_c"] is not None else ""
            self.lbl_bat_sub.setText(
                f"{bat['power_str']} ({bat['volt_v']} V • {bat['amp_a']} A){t_str}  |  "
                f"{self.t('mode')} {bat['mode_label']} • {self.t('health')} {bat['health_pct']}% ({bat['cycles']} {self.t('cycles')}){temp_s}"
            )

        cpu = d["cpu"]
        ram = d["ram"]
        th = d["thermal"]

        self.lbl_cpu_val.setText(f" CPU {cpu['usage_int']}% • {th['cpu_temp']:.0f}°C")
        self.bar_cpu.setValue(cpu["usage_int"])
        self.bar_cpu.setObjectName("CritBar" if th["cpu_temp"] >= 85 else ("WarnBar" if th["cpu_temp"] >= 72 else ""))
        self.bar_cpu.style().unpolish(self.bar_cpu)
        self.bar_cpu.style().polish(self.bar_cpu)

        self.lbl_ram_val.setText(f" RAM {ram['used_gb']}/{ram['total_gb']} {self.t('gb')} ({ram['pct']}%)")
        self.bar_ram.setValue(ram["pct"])
        self.bar_ram.setObjectName("CritBar" if ram["pct"] >= 90 else ("WarnBar" if ram["pct"] >= 75 else "GoodBar"))
        self.bar_ram.style().unpolish(self.bar_ram)
        self.bar_ram.style().polish(self.bar_ram)

        self.lbl_fan_val.setText(
            f" {self.t('fan')} : {th['fan_rpm']} RPM  •  NVMe : {th['nvme_temp']:.0f}°C  •  "
            f"CPU : {cpu['max_mhz']} MHz (PL1 {cpu['rapl_pl1_w']} W)"
        )

        # Tab 2 : détails système
        if "disk" in d:
            disk = d["disk"]
            self.lbl_sys_disk.setText(
                self.t("sys_disk", used=disk["used_gb"], total=disk["total_gb"], pct=disk["pct"], free=disk["free_gb"])
            )
            self.bar_disk.setValue(disk["pct"])
            self.bar_disk.setObjectName("CritBar" if disk["pct"] >= 90 else ("WarnBar" if disk["pct"] >= 80 else "GoodBar"))
            self.bar_disk.style().unpolish(self.bar_disk)
            self.bar_disk.style().polish(self.bar_disk)

        if bat.get("present"):
            temp_s = f"{bat['temp_c']} °C" if bat["temp_c"] is not None else "N/A"
            self.lbl_sys_bat.setText(
                f"{self.t('state')} : {bat['capacity']}% ({bat['status_fr']})\n"
                f"{self.t('mode')} : {bat['mode_label']}\n"
                f"{self.t('power')} : {bat['power_str']} ({bat['volt_v']} V / {bat['amp_a']} A)\n"
                f"{self.t('energy')} : {bat['cur_wh']}/{bat['full_wh']} Wh ({bat['cur_mah']}/{bat['full_mah']} mAh)\n"
                f"{self.t('design')} : {bat['design_wh']} Wh • {self.t('health')} {bat['health_pct']}% (-{bat['wear_pct']}%)\n"
                f"{self.t('cycles').capitalize()} : {bat['cycles']} • {self.t('temp')} : {temp_s}\n"
                f"{bat['model']} ({bat['manuf']}) • {bat['manuf_date']}"
            )

        sensor_lines = [f"• {k} : {v}" for k, v in th["sensors_list"]]
        sensor_lines.append(f"• CPU : {cpu['governor']} / {cpu['epp']} (Load {cpu['load_1m']})")
        sensor_lines.append(f"• Throttles : {cpu['pkg_throttles']} • Swap : {ram['swap_used_mb']} {self.t('mb')}")
        self.lbl_sys_sensors.setText("\n".join(sensor_lines))

        if "procs" in d:
            p = d["procs"]
            self.lbl_sys_pcpu.setText("\n".join(f"{n:<15} {c:>5}  (RAM {m})" for n, c, m in p["cpu"]))
            self.lbl_sys_pram.setText("\n".join(f"{n:<15} {m:>5}  (CPU {c})" for n, c, m in p["mem"]))

        self._fit_height()

    @staticmethod
    def _set_prop(widget: QWidget, prop: str, val: str) -> None:
        widget.setProperty(prop, val)
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    # ------------------------------------------------------------------
    # LISTES DÉPLIABLES WI-FI & BLUETOOTH
    # ------------------------------------------------------------------
    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _sync_conn_expand_visuals(self) -> None:
        any_open = self._wifi_expanded or self._bt_expanded
        self.wifi_list_frame.setVisible(self._wifi_expanded)
        self.bt_list_frame.setVisible(self._bt_expanded)
        self.conn_connector.setVisible(any_open)
        self.wifi_connector.setVisible(self._wifi_expanded)
        self.bt_connector.setVisible(self._bt_expanded)
        self.btn_wifi_expand.setText("▴" if self._wifi_expanded else "▾")
        self.btn_bt_expand.setText("▴" if self._bt_expanded else "▾")
        self._set_prop(self.wifi_card, "expanded", "true" if self._wifi_expanded else "false")
        self._set_prop(self.bt_card, "expanded", "true" if self._bt_expanded else "false")
        self._set_prop(self.btn_wifi_expand, "active", "true" if self._wifi_expanded else "false")
        self._set_prop(self.btn_bt_expand, "active", "true" if self._bt_expanded else "false")

    def _toggle_wifi_list(self) -> None:
        self._wifi_expanded = not self._wifi_expanded
        if self._wifi_expanded:
            self._bt_expanded = False
        self._sync_conn_expand_visuals()
        if self._wifi_expanded:
            self.trigger_refresh(rescan_wifi=True)
        self._fit_height()

    def _make_sublist_scroll(self, content_layout: QVBoxLayout, max_height: int = 190) -> QScrollArea:
        container = QWidget()
        container.setLayout(content_layout)
        scroll = QScrollArea()
        scroll.setProperty("class", "SubListScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(container)
        content_layout.activate()
        needed_h = container.sizeHint().height() + 4
        scroll.setFixedHeight(min(max(needed_h, 28), max_height))
        return scroll

    def _populate_wifi_list(self, wifi: dict[str, Any]) -> None:
        self._clear_layout(self.wifi_list_layout)
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel(f"  {self.t('wifi_networks')}")
        lbl.setProperty("class", "SectionLabel")
        lbl.setProperty("accent", "true")
        btn_scan = QPushButton("")
        btn_scan.setProperty("class", "IconSmall")
        btn_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_scan.clicked.connect(lambda: self.trigger_refresh(rescan_wifi=True))
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(btn_scan)
        w_hdr = QWidget()
        w_hdr.setLayout(hdr)
        self.wifi_list_layout.addWidget(w_hdr)

        nets = wifi.get("networks", [])
        if not wifi["enabled"]:
            self.wifi_list_layout.addWidget(QLabel(self.t("wifi_off")))
            return
        if not nets:
            self.wifi_list_layout.addWidget(QLabel(self.t("wifi_none")))
            return
        rows_l = QVBoxLayout()
        rows_l.setContentsMargins(0, 0, 2, 0)
        rows_l.setSpacing(2)
        for net in nets:
            row_w = QWidget()
            row_l = QHBoxLayout(row_w)
            row_l.setContentsMargins(0, 0, 0, 0)
            row_l.setSpacing(4)
            lock = " " if net.get("secured") else ""
            prefix = "✔ " if net["active"] else "   "
            b = QPushButton(f"{prefix}{net['ssid']}{lock}  ({net['signal']}%)")
            b.setProperty("class", "ListItem")
            b.setProperty("connected", "true" if net["active"] else "false")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, n=net: self._on_wifi_net_clicked(n))
            row_l.addWidget(b, 1)

            if net["active"]:
                b_disc = QPushButton(self.t("wifi_disconnect"))
                b_disc.setProperty("class", "IconSmall")
                b_disc.setCursor(Qt.CursorShape.PointingHandCursor)
                b_disc.clicked.connect(lambda: self._run_bg(tm.disconnect_wifi, 700))
                row_l.addWidget(b_disc)
            if net.get("saved"):
                b_fgt = QPushButton("")
                b_fgt.setProperty("class", "IconSmall")
                b_fgt.setToolTip(self.t("wifi_forget"))
                b_fgt.setCursor(Qt.CursorShape.PointingHandCursor)
                b_fgt.clicked.connect(lambda _=False, s=net["ssid"]: self._run_bg(lambda: tm.forget_wifi_ssid(s), 700))
                row_l.addWidget(b_fgt)
            rows_l.addWidget(row_w)
        self.wifi_list_layout.addWidget(self._make_sublist_scroll(rows_l))

    def _on_wifi_net_clicked(self, net: dict[str, Any]) -> None:
        ssid = net["ssid"]
        if net.get("active"):
            return
        pwd: str | None = None
        if net.get("secured") and not net.get("saved"):
            text, ok = QInputDialog.getText(
                self,
                self.t("wifi_pwd_title"),
                self.t("wifi_pwd_prompt", ssid=ssid),
                QLineEdit.EchoMode.Password,
            )
            if not ok or not text:
                return
            pwd = text

        def do_connect() -> None:
            ok_c, err = tm.connect_wifi_ssid(ssid, password=pwd)
            if not ok_c:
                tm.send_notification(self.t("wifi_err"), f"{ssid}: {err[:120]}", icon="", sync_id="9918")

        self._run_bg(do_connect, 1000)

    def _toggle_bt_list(self) -> None:
        self._bt_expanded = not self._bt_expanded
        if self._bt_expanded:
            self._wifi_expanded = False
        self._sync_conn_expand_visuals()
        if self._bt_expanded:
            self.trigger_refresh()
        self._fit_height()

    def _populate_bt_list(self, bt: dict[str, Any]) -> None:
        self._clear_layout(self.bt_list_layout)
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel(f"  {self.t('bt_paired')}")
        lbl.setProperty("class", "SectionLabel")
        lbl.setProperty("accent", "true")
        hdr.addWidget(lbl)
        hdr.addStretch()

        if bt["powered"]:
            btn_add = QPushButton(self.t("bt_scanning") if self._bt_scanning else self.t("bt_add_new"))
            btn_add.setProperty("class", "IconSmall")
            btn_add.setEnabled(not self._bt_scanning)
            btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_add.clicked.connect(self._start_bt_scan)
            hdr.addWidget(btn_add)

        w_hdr = QWidget()
        w_hdr.setLayout(hdr)
        self.bt_list_layout.addWidget(w_hdr)

        if not bt["powered"]:
            self.bt_list_layout.addWidget(QLabel(self.t("bt_off")))
            return

        devs = bt.get("devices", [])
        if not devs and not self._bt_new_devices and not self._bt_scanning:
            self.bt_list_layout.addWidget(QLabel(self.t("bt_none")))
        else:
            rows_l = QVBoxLayout()
            rows_l.setContentsMargins(0, 0, 2, 0)
            rows_l.setSpacing(2)
            for dev in devs:
                row_w = QWidget()
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(0, 0, 0, 0)
                row_l.setSpacing(4)
                prefix = "● " if dev["connected"] else "○ "
                state_txt = self.t("connected") if dev["connected"] else self.t("connect")
                bat_txt = f" • {dev['battery']}%" if dev.get("battery") is not None else ""
                b = QPushButton(f"{prefix}{dev['name']}{bat_txt}  —  {state_txt}")
                b.setProperty("class", "ListItem")
                b.setProperty("connected", "true" if dev["connected"] else "false")
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(
                    lambda _=False, m=dev["mac"], c=dev["connected"]: self._run_bg(
                        lambda: tm.toggle_bluetooth_device(m, c), 900
                    )
                )
                row_l.addWidget(b, 1)

                b_fgt = QPushButton("")
                b_fgt.setProperty("class", "IconSmall")
                b_fgt.setToolTip(self.t("bt_forget"))
                b_fgt.setCursor(Qt.CursorShape.PointingHandCursor)
                b_fgt.clicked.connect(lambda _=False, m=dev["mac"]: self._run_bg(lambda: tm.remove_bt_device(m), 700))
                row_l.addWidget(b_fgt)
                rows_l.addWidget(row_w)

            # Nouveaux appareils découverts (scan)
            for nd in self._bt_new_devices:
                row_w = QWidget()
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(0, 0, 0, 0)
                row_l.setSpacing(4)
                lb = QLabel(f"  + {nd['name']}")
                lb.setProperty("class", "Subtle")
                bp = QPushButton(self.t("bt_pair"))
                bp.setProperty("class", "IconSmall")
                bp.setCursor(Qt.CursorShape.PointingHandCursor)
                bp.clicked.connect(lambda _=False, m=nd["mac"], n=nd["name"]: self._pair_new_bt(m, n))
                row_l.addWidget(lb, 1)
                row_l.addWidget(bp)
                rows_l.addWidget(row_w)

            if rows_l.count() > 0:
                self.bt_list_layout.addWidget(self._make_sublist_scroll(rows_l))

        self._fit_height()

    def _start_bt_scan(self) -> None:
        if self._bt_scanning:
            return
        self._bt_scanning = True
        self._bt_new_devices = []
        self.trigger_refresh()

        def worker() -> None:
            found = tm.scan_new_bt_devices(timeout_s=5)
            if not self._closing:
                self.bt_scan_ready.emit(found)

        threading.Thread(target=worker, daemon=True).start()

    def _on_bt_scan_ready(self, found: list) -> None:
        self._bt_scanning = False
        self._bt_new_devices = found
        if not found:
            tm.send_notification(self.t("bluetooth"), self.t("bt_no_new"), icon="", sync_id="9923")
        self.trigger_refresh()

    def _pair_new_bt(self, mac: str, name: str) -> None:
        def do_pair() -> None:
            ok, err = tm.pair_and_connect_bt_device(mac)
            if ok:
                tm.send_notification(self.t("bluetooth"), f"{name} — {self.t('bt_pair_ok')}", icon="", sync_id="9924")
            else:
                tm.send_notification(self.t("bluetooth"), f"{name}: {self.t('bt_pair_fail')} ({err[:80]})", icon="", sync_id="9924")

        self._bt_new_devices = [d for d in self._bt_new_devices if d["mac"] != mac]
        self._run_bg(do_pair, 1200)

    # ------------------------------------------------------------------
    # ACTIONS CONTRÔLE
    # ------------------------------------------------------------------
    def _on_wifi_toggle(self) -> None:
        cur = self.btn_wifi.property("active") == "true"
        self._run_bg(lambda: tm.set_wifi_enabled(not cur), 600)

    def _on_bt_toggle(self) -> None:
        cur = self.btn_bt.property("active") == "true"
        self._run_bg(lambda: tm.set_bluetooth_powered(not cur), 600)

    def _update_bri_visuals(self, pct: int) -> None:
        icon, col = tm.brightness_icon_and_color(pct)
        self.lbl_disp_title.setText(f'<span style="color:{col};">{icon}</span>  {self.t("screen")}')
        self.lbl_bri_pct.setText(f"{pct}%")

    def _update_vol_visuals(self, vol: int, muted: bool) -> None:
        icon, col = tm.volume_icon_and_color(vol, muted)
        self.lbl_aud_title.setText(f'<span style="color:{col};">{icon}</span>  {self.t("sound")}')
        self.lbl_vol_pct.setText(self.t("muted") if muted else f"{vol}%")
        self.btn_mute.setText(icon)
        self._set_prop(self.btn_mute, "muted", "true" if muted else "false")

    def _throttle_apply(self, key: str, value: int, fn) -> None:
        self._throttle_vals[key] = value
        if key not in self._throttle_timers:
            tmr = QTimer(self)
            tmr.setSingleShot(True)
            tmr.setInterval(55)
            tmr.timeout.connect(lambda k=key, f=fn: f(self._throttle_vals[k]))
            self._throttle_timers[key] = tmr
        if not self._throttle_timers[key].isActive():
            self._throttle_timers[key].start()

    def _on_bri_changed(self, val: int) -> None:
        self._update_bri_visuals(val)
        if self._slider_dragging:
            self._throttle_apply("bri", val, tm.set_brightness_pct)

    def _on_bri_released(self) -> None:
        self._slider_dragging = False
        if "bri" in self._throttle_timers:
            self._throttle_timers["bri"].stop()
        tm.set_brightness_pct(self.slider_bri.value())

    def _populate_disp_modes_for(self, out_name: str) -> None:
        out = next((o for o in self._disp_outputs if o["name"] == out_name), None)
        if not out:
            return
        modes = out.get("modes", [])
        new_specs = [m["spec"] for m in modes]
        cur_spec = out.get("current_spec", "")
        if new_specs != self._disp_mode_specs or self.combo_disp_mode.currentData() != cur_spec:
            self.combo_disp_mode.blockSignals(True)
            self.combo_disp_mode.clear()
            self._disp_mode_specs = new_specs
            active_idx = 0
            for idx, m in enumerate(modes):
                self.combo_disp_mode.addItem(m["label"], m["spec"])
                if m["spec"] == cur_spec or m.get("current"):
                    active_idx = idx
            self.combo_disp_mode.setCurrentIndex(active_idx)
            self.combo_disp_mode.blockSignals(False)

    def _on_disp_out_selected(self, idx: int) -> None:
        out_name = self.combo_disp_out.itemData(idx)
        if out_name:
            self._disp_selected_out = out_name
            self._disp_mode_specs = []
            self._populate_disp_modes_for(out_name)

    def _on_disp_mode_selected(self, idx: int) -> None:
        out_name = self._disp_selected_out or self.combo_disp_out.currentData()
        spec = self.combo_disp_mode.itemData(idx)
        if out_name and spec:
            self._run_bg(lambda: tm.set_display_mode(out_name, spec, notify=True), 500)

    def _on_toggle_hz(self) -> None:
        target = "48" if getattr(self, "_current_hz", "60") == "60" else "60"
        self._run_bg(lambda: tm.set_edp_refresh_rate(target), 400)

    def _on_vol_changed(self, val: int) -> None:
        self._update_vol_visuals(val, getattr(self, "_aud_muted", False))
        if self._slider_dragging:
            self._throttle_apply("vol", val, tm.set_volume_pct)

    def _on_vol_released(self) -> None:
        self._slider_dragging = False
        if "vol" in self._throttle_timers:
            self._throttle_timers["vol"].stop()
        tm.set_volume_pct(self.slider_vol.value())

    def _on_toggle_mute(self) -> None:
        new_muted = not getattr(self, "_aud_muted", False)
        self._aud_muted = new_muted
        self._update_vol_visuals(self.slider_vol.value(), new_muted)
        self._run_bg(tm.toggle_mute, 80)

    def _update_mic_visuals(self, vol: int, muted: bool) -> None:
        icon = "" if muted else ""
        col = "#ff453a" if muted else ("#ff9f0a" if vol > 100 else "#64d2ff")
        self.lbl_mic_icon.setText(f'<span style="color:{col};">{icon}</span>')
        self.lbl_mic_pct.setText(self.t("muted") if muted else f"{vol}%")
        self.btn_mic.setText(icon)
        self._set_prop(self.btn_mic, "muted", "true" if muted else "false")

    def _on_mic_changed(self, val: int) -> None:
        self._update_mic_visuals(val, getattr(self, "_mic_muted", False))
        if self._slider_dragging:
            self._throttle_apply("mic", val, tm.set_mic_volume_pct)

    def _on_mic_released(self) -> None:
        self._slider_dragging = False
        if "mic" in self._throttle_timers:
            self._throttle_timers["mic"].stop()
        tm.set_mic_volume_pct(self.slider_mic.value())

    def _on_toggle_mic(self) -> None:
        new_muted = not getattr(self, "_mic_muted", False)
        self._mic_muted = new_muted
        self._update_mic_visuals(self.slider_mic.value(), new_muted)
        self._run_bg(tm.toggle_mic_mute, 80)

    def _on_toggle_dnd(self) -> None:
        cur = self.btn_dnd.property("state") == "travel"
        self._set_prop(self.btn_dnd, "state", "" if cur else "travel")
        self._run_bg(tm.toggle_dnd, 80)

    def _on_toggle_caffeine(self) -> None:
        if tm.is_caffeine_enabled():
            self._run_bg(lambda: tm.stop_caffeine(notify=True), 150)
            return
        self._open_caffeine_menu()

    def _open_caffeine_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(QSS)
        for mins in tm.CAFFEINE_SLOTS_MIN:
            label = f"∞  {self.t('caffeine_inf')}" if mins == 0 else (
                f"  {mins // 60}h" if mins % 60 == 0 else (
                    f"  {mins // 60}h {mins % 60:02d}" if mins > 60 else f"  {mins} min"
                )
            )
            act = menu.addAction(label)
            act.triggered.connect(lambda _=False, m=mins: self._run_bg(lambda: tm.start_caffeine(minutes=m, notify=True), 150))
        pos = self.btn_caffeine.mapToGlobal(self.btn_caffeine.rect().bottomLeft())
        menu.exec(pos)

    def _build_power_page(self) -> QWidget:
        """Page intégrée Session & Alimentation style LXQt avec badges d'icônes colorés."""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        card = self._make_card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(12)

        title = QLabel(f"  {self.t('pwr_dialog_title')}")
        title.setProperty("class", "Title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(title)

        grid = QGridLayout()
        grid.setSpacing(10)
        actions = [
            ("logout", "", "#64d2ff", "rgba(100, 210, 255, 0.20)", "pwr_logout", "pwr_desc_logout", False, False),
            ("lock", "", "#bf5af2", "rgba(191, 90, 242, 0.20)", "pwr_lock", "pwr_desc_lock", False, False),
            ("suspend", "", "#0a84ff", "rgba(10, 132, 255, 0.22)", "pwr_suspend", "pwr_desc_suspend", False, False),
            ("hibernate", "", "#32ade6", "rgba(50, 173, 230, 0.20)", "pwr_hibernate", "pwr_desc_hibernate", False, False),
            ("reboot", "", "#ff9f0a", "rgba(255, 159, 10, 0.22)", "pwr_reboot", "pwr_desc_reboot", True, True),
            ("poweroff", "", "#ff453a", "rgba(255, 69, 58, 0.24)", "pwr_poweroff", "pwr_desc_poweroff", True, True),
        ]
        for idx, (act, icon, fg, bg, tkey, dkey, confirm, danger) in enumerate(actions):
            short = self.t(tkey).split(" ", 1)[-1]
            b = QPushButton()
            b.setProperty("class", "LeaveTile")
            if danger:
                b.setProperty("danger", "true")
            b.setToolTip(self.t(dkey))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(96)

            bl = QVBoxLayout(b)
            bl.setContentsMargins(8, 12, 8, 10)
            bl.setSpacing(7)
            bl.setAlignment(Qt.AlignmentFlag.AlignCenter)

            badge = QLabel(icon)
            badge.setFixedSize(44, 44)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            badge.setStyleSheet(
                f"font-family: 'Font Awesome 6 Free Solid', 'Font Awesome 5 Free Solid', sans-serif;"
                f"font-size: 19px; color: {fg}; background-color: {bg};"
                f"border: 1px solid {fg}; border-radius: 22px;"
            )
            lbl = QLabel(short)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #f5f5f7; background: transparent;")

            bl.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)
            bl.addWidget(lbl, 0, Qt.AlignmentFlag.AlignHCenter)

            b.clicked.connect(lambda _=False, a=act, k=tkey, c=confirm: self._on_power_action(a, k, c))
            grid.addWidget(b, idx // 3, idx % 3)
        cl.addLayout(grid)

        btn_cancel = QPushButton(f"←  {self.t('pwr_cancel')}")
        btn_cancel.setProperty("class", "ModePill")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(lambda: self.switch_tab(0))
        cl.addWidget(btn_cancel)
        lay.addWidget(card)
        return page

    def _open_lxqt_power_dialog(self) -> None:
        """Affiche la page Session & Alimentation directement dans la fenêtre principale."""
        self.stack.setCurrentIndex(self._power_page_idx)
        for b in self.tab_btns:
            b.setProperty("active", "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self._fit_height()

    def _on_toggle_night_light(self) -> None:
        self._run_bg(tm.toggle_night_light, 250)

    def _on_bt_card_combo_selected(self, idx: int) -> None:
        cname = self.combo_bt_cards.itemData(idx)
        if cname:
            self._active_bt_card = cname
            self.trigger_refresh()

    def _on_sink_selected(self, idx: int) -> None:
        if 0 <= idx < len(self._sink_map):
            sink = self._sink_map[idx]
            self._run_bg(lambda: tm.set_default_sink(sink), 300)

    def _on_source_selected(self, idx: int) -> None:
        if 0 <= idx < len(self._source_map):
            src = self._source_map[idx]
            self._run_bg(lambda: tm.set_default_source(src), 300)

    def _on_set_bt_profile(self, mode: str) -> None:
        if self._active_bt_card:
            card = self._active_bt_card
            self._run_bg(lambda: tm.set_bt_card_profile(card, mode, switch_sink=True, switch_source=True), 800)

    def _on_set_pprof(self, profile: str) -> None:
        p_states = {"power-saver": "eco", "balanced": "normal", "performance": "travel"}
        for key, btn in self.btn_pprof.items():
            self._set_prop(btn, "state", p_states[key] if key == profile else "")
        self._pool.submit(tm.set_power_profile, profile)

    def _on_set_bmode(self, mode: str) -> None:
        for key, btn in self.btn_bmode.items():
            self._set_prop(btn, "state", key if key == mode else "")
        self._run_bg(lambda: tm.set_battery_mode(mode), 250)

    # ------------------------------------------------------------------
    # ENREGISTREMENT PARAMÈTRES WAYBAR
    # ------------------------------------------------------------------
    def _on_save_settings(self) -> None:
        prev_unified = bool(self.cfg.get("unified_waybar", True))
        prev_interval = int(self.cfg.get("refresh_interval", 3))
        prev_lang = self.lang

        for k, cb in self.chk_items.items():
            self.cfg["bar_items"][k] = cb.isChecked()
        self.cfg["compact_mode"] = self.chk_compact.isChecked()
        self.cfg["hide_fan_when_zero"] = self.chk_hide_fan.isChecked()
        self.cfg["auto_close_on_blur"] = self.chk_autoclose.isChecked()
        self.cfg["unified_waybar"] = self.chk_unified.isChecked()
        self.cfg["scroll_action"] = "brightness" if self.combo_scroll.currentIndex() == 1 else "volume"
        self.cfg["refresh_interval"] = int(self.spin_interval.value())
        self.cfg["language"] = str(self.combo_lang.currentData() or "auto")
        self.cfg["notifications_mode"] = str(self.combo_notif.currentData() or "auto")
        self.cfg["caffeine_duration_min"] = int(self.combo_caff_dur.currentData() or 0)
        self.cfg["pomodoro_enabled"] = self.chk_pomodoro.isChecked()
        self.cfg["display_tool"] = str(self.combo_display_tool.currentData() or "auto")

        tm.save_config(self.cfg)
        if self.cfg["unified_waybar"] != prev_unified or self.cfg["refresh_interval"] != prev_interval:
            tm.apply_waybar_mode(self.cfg["unified_waybar"], self.cfg["refresh_interval"])
        else:
            tm.refresh_waybar(reload_config=False)

        new_lang = tm.get_active_lang(self.cfg)
        if new_lang != prev_lang:
            # Réouvre immédiatement le panneau dans la nouvelle langue sur l'onglet Config
            self.close()
            subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--settings"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return

        self.lbl_save_status.setText(self.t("applied"))
        QTimer.singleShot(3000, lambda: self.lbl_save_status.setText(""))

    def _on_test_notification(self) -> None:
        self.cfg["notifications_mode"] = str(self.combo_notif.currentData() or "auto")
        tm.save_config(self.cfg)
        tm.send_notification(
            self.t("notif_test_title"),
            self.t("notif_test_body"),
            icon="",
            sync_id="9917",
            timeout_ms=3000,
            cfg=self.cfg,
        )


def main() -> None:
    args = sys.argv[1:]
    open_settings = "--settings" in args
    toggle = "--toggle" in args
    resident = "--daemon" in args

    if (toggle or open_settings) and _send_to_existing_instance(open_settings=open_settings):
        return

    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(f"{os.getpid()}\n", encoding="utf-8")

    layer_shell.enable_layer_shell()
    app = QApplication(sys.argv)
    app.setApplicationName("control-center-plugin")
    app.setDesktopFileName("control-center-plugin")
    if resident:
        app.setQuitOnLastWindowClosed(False)

    win = ControlCenterWindow(initial_tab=3 if open_settings else 0, resident=resident)

    # Serveur socket UNIX natif Qt (0 % CPU au repos, réveil instantané dans la boucle C++ Qt)
    Path(SOCK_PATH).unlink(missing_ok=True)
    server = QLocalServer(app)
    server.listen(SOCK_PATH)

    def _on_ipc_conn() -> None:
        conn = server.nextPendingConnection()
        if not conn:
            return
        if conn.waitForReadyRead(150):
            cmd = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip()
            if cmd == "settings":
                win.present_tab(3)
            elif cmd == "show":
                win.present_tab(0)
            elif cmd == "hide":
                win.hide()
                win.timer.stop()
            elif cmd == "quit":
                win._force_quit = True
                win.close()
                app.quit()
            else:
                win.toggle_visible()
        conn.disconnectFromServer()
        conn.deleteLater()

    server.newConnection.connect(_on_ipc_conn)

    def _quit_app(*_a) -> None:
        win._force_quit = True
        win.close()
        app.quit()

    # Réveil événementiel SIGTERM/SIGINT sans timer 1 Hz (0 wakeup/s au repos)
    sig_rsock, sig_wsock = socket.socketpair()
    sig_rsock.setblocking(False)
    sig_wsock.setblocking(False)
    signal.set_wakeup_fd(sig_wsock.fileno(), warn_on_full_buffer=False)
    sig_notifier = QSocketNotifier(sig_rsock.fileno(), QSocketNotifier.Type.Read, app)

    def _on_sig_wakeup() -> None:
        try:
            sig_rsock.recv(64)
        except OSError:
            pass
        _quit_app()

    sig_notifier.activated.connect(_on_sig_wakeup)

    signal.signal(signal.SIGTERM, lambda *_a: None)
    signal.signal(signal.SIGINT, lambda *_a: None)

    if not resident:
        win.show()
        win.raise_()
        win.activateWindow()

    try:
        rc = app.exec()
    finally:
        signal.set_wakeup_fd(-1)
        sig_notifier.setEnabled(False)
        sig_rsock.close()
        sig_wsock.close()
        server.close()
        Path(SOCK_PATH).unlink(missing_ok=True)
        try:
            if PID_FILE.is_file() and PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                PID_FILE.unlink(missing_ok=True)
        except Exception:
            pass
    sys.exit(rc)


if __name__ == "__main__":
    main()
