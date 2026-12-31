#!/usr/bin/env python3
"""Ancrage Wayland wlr-layer-shell pour PyQt6 via libLayerShellQtInterface.so.6 (sans dépendance externe).

Permet de fixer le panneau Centre de Contrôle juste sous (ou au-dessus de) la Waybar
à droite de l'écran actif, sans dépendre de coordonnées absolues ni d'une règle labwc figée.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
from pathlib import Path
from typing import Any

# Constantes ABI vérifiées via LayerShellQt::Window::staticMetaObject (layer-shell-qt 6.x)
ANCHOR_NONE = 0
ANCHOR_TOP = 1
ANCHOR_BOTTOM = 2
ANCHOR_LEFT = 4
ANCHOR_RIGHT = 8

LAYER_BACKGROUND = 0
LAYER_BOTTOM = 1
LAYER_TOP = 2
LAYER_OVERLAY = 3

KEYBOARD_NONE = 0
KEYBOARD_EXCLUSIVE = 1
KEYBOARD_ON_DEMAND = 2

SCREEN_FROM_QWINDOW = 0
SCREEN_FROM_COMPOSITOR = 1


class _QMargins(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


_LIB: ctypes.CDLL | None = None
_ENABLED = False
_HAS_ACTIVATE_ON_SHOW = False


def _is_wayland_session() -> bool:
    if os.environ.get("QT_QPA_PLATFORM", "").lower().startswith("xcb"):
        return False
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"


def _load_lib() -> ctypes.CDLL | None:
    global _LIB, _HAS_ACTIVATE_ON_SHOW
    if _LIB is not None:
        return _LIB
    for name in ("libLayerShellQtInterface.so.6", "libLayerShellQtInterface.so"):
        try:
            lib = ctypes.CDLL(name)
            lib._ZN12LayerShellQt5Shell13useLayerShellEv.argtypes = []
            lib._ZN12LayerShellQt5Shell13useLayerShellEv.restype = None
            lib._ZN12LayerShellQt6Window3getEP7QWindow.argtypes = [ctypes.c_void_p]
            lib._ZN12LayerShellQt6Window3getEP7QWindow.restype = ctypes.c_void_p
            lib._ZN12LayerShellQt6Window10setAnchorsE6QFlagsINS0_6AnchorEE.argtypes = [ctypes.c_void_p, ctypes.c_int32]
            lib._ZN12LayerShellQt6Window10setAnchorsE6QFlagsINS0_6AnchorEE.restype = None
            lib._ZN12LayerShellQt6Window10setMarginsERK8QMargins.argtypes = [ctypes.c_void_p, ctypes.POINTER(_QMargins)]
            lib._ZN12LayerShellQt6Window10setMarginsERK8QMargins.restype = None
            lib._ZN12LayerShellQt6Window8setLayerENS0_5LayerE.argtypes = [ctypes.c_void_p, ctypes.c_int32]
            lib._ZN12LayerShellQt6Window8setLayerENS0_5LayerE.restype = None
            lib._ZN12LayerShellQt6Window24setKeyboardInteractivityENS0_21KeyboardInteractivityE.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int32,
            ]
            lib._ZN12LayerShellQt6Window24setKeyboardInteractivityENS0_21KeyboardInteractivityE.restype = None
            lib._ZN12LayerShellQt6Window26setWantsToBeOnActiveScreenEb.argtypes = [ctypes.c_void_p, ctypes.c_bool]
            lib._ZN12LayerShellQt6Window26setWantsToBeOnActiveScreenEb.restype = None
            try:
                lib._ZN12LayerShellQt6Window17setActivateOnShowEb.argtypes = [ctypes.c_void_p, ctypes.c_bool]
                lib._ZN12LayerShellQt6Window17setActivateOnShowEb.restype = None
                _HAS_ACTIVATE_ON_SHOW = True
            except AttributeError:
                _HAS_ACTIVATE_ON_SHOW = False
            _LIB = lib
            return lib
        except (OSError, AttributeError):
            continue
    return None


def enable_layer_shell() -> bool:
    """Active wlr-layer-shell pour Qt Wayland. À appeler AVANT la création de QApplication."""
    global _ENABLED
    if _ENABLED:
        return True
    if not _is_wayland_session():
        return False
    lib = _load_lib()
    if lib is None:
        return False
    try:
        lib._ZN12LayerShellQt5Shell13useLayerShellEv()
        _ENABLED = True
        return True
    except Exception:
        return False


def is_enabled() -> bool:
    return _ENABLED


def detect_waybar_position(waybar_cfg: Path | None = None) -> str:
    """Retourne 'top' ou 'bottom' selon la configuration Waybar."""
    cfg_path = waybar_cfg or (Path.home() / ".config" / "waybar" / "config.jsonc")
    try:
        if cfg_path.is_file():
            raw = cfg_path.read_text(encoding="utf-8")
            clean = re.sub(r"//.*", "", raw)
            data = json.loads(clean)
            if isinstance(data, list) and data:
                data = data[0]
            if isinstance(data, dict):
                pos = str(data.get("position", "top")).lower()
                if pos in ("top", "bottom"):
                    return pos
    except Exception:
        pass
    return "top"


def attach_panel(widget: Any, position: str = "top", margin_edge: int = 8, margin_bar: int = 4) -> bool:
    """Configure un QWidget de premier niveau comme surface wlr-layer-shell ancrée à la Waybar."""
    if not _ENABLED or _LIB is None:
        return False
    try:
        from PyQt6 import sip

        # Crée le QWindow natif sans afficher la fenêtre
        widget.winId()
        qwin = widget.windowHandle()
        if qwin is None:
            return False
        qwin_ptr = sip.unwrapinstance(qwin)
        ls_win = _LIB._ZN12LayerShellQt6Window3getEP7QWindow(ctypes.c_void_p(qwin_ptr))
        if not ls_win:
            return False

        ls_ptr = ctypes.c_void_p(ls_win)
        if position == "bottom":
            anchors = ANCHOR_BOTTOM | ANCHOR_RIGHT
            margins = _QMargins(0, 0, margin_edge, margin_bar)
        else:
            anchors = ANCHOR_TOP | ANCHOR_RIGHT
            margins = _QMargins(0, margin_bar, margin_edge, 0)

        _LIB._ZN12LayerShellQt6Window8setLayerENS0_5LayerE(ls_ptr, LAYER_TOP)
        _LIB._ZN12LayerShellQt6Window10setAnchorsE6QFlagsINS0_6AnchorEE(ls_ptr, anchors)
        _LIB._ZN12LayerShellQt6Window10setMarginsERK8QMargins(ls_ptr, ctypes.byref(margins))
        _LIB._ZN12LayerShellQt6Window24setKeyboardInteractivityENS0_21KeyboardInteractivityE(
            ls_ptr, KEYBOARD_ON_DEMAND
        )
        _LIB._ZN12LayerShellQt6Window26setWantsToBeOnActiveScreenEb(ls_ptr, True)
        if _HAS_ACTIVATE_ON_SHOW:
            _LIB._ZN12LayerShellQt6Window17setActivateOnShowEb(ls_ptr, True)
        return True
    except Exception:
        return False
