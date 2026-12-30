#!/usr/bin/env python3
"""Helpers d'icônes Font Awesome 6 et couleurs dynamiques (luminosité, volume)."""
from __future__ import annotations


def brightness_icon_and_color(pct: int) -> tuple[str, str]:
    """Retourne (icône FA6, couleur hex) selon le % réel de luminosité."""
    if pct <= 20:
        return "", "#98989d"
    if pct <= 49:
        return "", "#c7c7cc"
    if pct <= 79:
        return "", "#f5f5f7"
    return "", "#ffd60a"


def bluetooth_icon_and_color(powered: bool, connected: bool) -> tuple[str, str, bool]:
    """Retourne (icône FA6, couleur hex, bold) selon l'état Bluetooth.

    - Éteint : fa-bluetooth-b () gris foncé
    - Allumé non connecté : fa-bluetooth-b () gris clair
    - Connecté : fa-bluetooth badge () bleu gras
    """
    if not powered:
        return "", "#6e6e73", False
    if connected:
        return "", "#0a84ff", True
    return "", "#d1d1d6", False


def volume_icon_and_color(vol: int, muted: bool) -> tuple[str, str]:
    """Retourne (icône FA6, couleur hex) selon le % réel du volume et l'état muet."""
    if muted:
        return "", "#8e8e93"
    if vol <= 0:
        return "", "#8e8e93"
    if vol < 50:
        return "", "#d1d1d6"
    if vol < 80:
        return "", "#f5f5f7"
    if vol <= 100:
        return "", "#64d2ff"
    return "", "#ff9f0a"
