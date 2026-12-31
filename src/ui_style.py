#!/usr/bin/env python3
"""Feuille de style Qt (QSS) et widgets de base pour le Centre de Contrôle macOS."""
from __future__ import annotations

from PyQt6.QtCore import QSize
from PyQt6.QtWidgets import QStackedWidget

QSS = """
QWidget#RootContainer {
    background-color: rgba(26, 26, 32, 244);
    border: 1px solid rgba(255, 255, 255, 0.15);
    border-radius: 16px;
    color: #f5f5f7;
    font-family: "Inter", "Font Awesome 6 Free Solid", sans-serif;
    font-size: 11.5px;
}

QFrame.Card {
    background-color: rgba(255, 255, 255, 0.065);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 13px;
}

QFrame.Card[expanded="true"] {
    background-color: rgba(10, 132, 255, 0.14);
    border: 1px solid rgba(10, 132, 255, 0.62);
}

QFrame.SubListConnector {
    background-color: rgba(10, 132, 255, 0.62);
    border: none;
    border-radius: 2px;
}

QFrame.SubList {
    background-color: rgba(12, 22, 38, 0.78);
    border: 1px solid rgba(10, 132, 255, 0.48);
    border-radius: 11px;
}

QScrollArea.SubListScroll, QScrollArea.SubListScroll > QWidget > QWidget {
    background: transparent;
    border: none;
}

QScrollArea.SubListScroll QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 2px 0px 2px 2px;
}

QScrollArea.SubListScroll QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 0.25);
    border-radius: 3px;
    min-height: 22px;
}

QScrollArea.SubListScroll QScrollBar::handle:vertical:hover {
    background: rgba(100, 210, 255, 0.60);
}

QScrollArea.SubListScroll QScrollBar::add-line:vertical,
QScrollArea.SubListScroll QScrollBar::sub-line:vertical,
QScrollArea.SubListScroll QScrollBar::add-page:vertical,
QScrollArea.SubListScroll QScrollBar::sub-page:vertical {
    background: none;
    height: 0px;
}

QLabel {
    color: #f5f5f7;
    background: transparent;
}

QLabel.Title {
    font-size: 12px;
    font-weight: 600;
    color: #f5f5f7;
}

QLabel.Subtle {
    font-size: 10.5px;
    color: rgba(235, 235, 245, 0.65);
}

QLabel.SectionLabel {
    font-size: 10.5px;
    font-weight: 600;
    color: rgba(235, 235, 245, 0.72);
}

QLabel.SectionLabel[accent="true"] {
    color: #64d2ff;
    font-family: "Font Awesome 6 Free Solid", "Inter", sans-serif;
    font-size: 11px;
}

QLabel.MonoValue {
    font-size: 11px;
    font-weight: 600;
    color: #f5f5f7;
}

QFrame#SegmentedBar {
    background-color: rgba(255, 255, 255, 0.08);
    border-radius: 10px;
    padding: 2px;
}

QPushButton.TabBtn {
    background: transparent;
    color: rgba(235, 235, 245, 0.72);
    border: none;
    border-radius: 8px;
    padding: 5px 10px;
    font-weight: 600;
    font-size: 11.5px;
}

QPushButton.TabBtn:hover {
    color: #ffffff;
}

QPushButton.TabBtn[active="true"] {
    background-color: rgba(255, 255, 255, 0.19);
    color: #ffffff;
}

QPushButton#CloseBtn {
    background-color: rgba(255, 255, 255, 0.08);
    color: rgba(245, 245, 247, 0.8);
    border: none;
    border-radius: 12px;
    font-size: 12px;
    font-weight: 700;
}

QPushButton#CloseBtn:hover {
    background-color: rgba(255, 69, 58, 0.85);
    color: #ffffff;
}

QPushButton.CircleToggle {
    background-color: rgba(255, 255, 255, 0.14);
    color: #f5f5f7;
    border: none;
    border-radius: 17px;
    font-family: "Font Awesome 6 Free Solid", "Inter", sans-serif;
    font-size: 14px;
    min-width: 34px;
    max-width: 34px;
    min-height: 34px;
    max-height: 34px;
}

QPushButton.CircleToggle:hover {
    background-color: rgba(255, 255, 255, 0.22);
}

QPushButton.CircleToggle[active="true"] {
    background-color: #0a84ff;
    color: #ffffff;
}

QPushButton.IconSmall {
    background-color: rgba(255, 255, 255, 0.09);
    color: #f5f5f7;
    border: none;
    border-radius: 7px;
    padding: 4px 8px;
    font-family: "Font Awesome 6 Free Solid", "Inter", sans-serif;
    font-size: 11px;
    font-weight: 600;
}

QPushButton.IconSmall:hover {
    background-color: rgba(255, 255, 255, 0.18);
}

QPushButton.IconSmall[active="true"] {
    background-color: #0a84ff;
    color: #ffffff;
}

QPushButton.IconSmall[muted="true"] {
    background-color: rgba(255, 69, 58, 0.78);
    color: #ffffff;
}

QPushButton.ModePill {
    background-color: rgba(255, 255, 255, 0.08);
    color: rgba(245, 245, 247, 0.86);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 9px;
    padding: 5px 6px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton.ModePill:hover {
    background-color: rgba(255, 255, 255, 0.15);
}

QPushButton.ModePill[state="eco"] {
    background-color: rgba(48, 209, 88, 0.28);
    border: 1px solid #30d158;
    color: #30d158;
}

QPushButton.ModePill[state="normal"] {
    background-color: rgba(100, 210, 255, 0.26);
    border: 1px solid #64d2ff;
    color: #64d2ff;
}

QPushButton.ModePill[state="travel"] {
    background-color: rgba(255, 159, 10, 0.28);
    border: 1px solid #ff9f0a;
    color: #ff9f0a;
}

QPushButton.ModePill:disabled {
    background-color: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.04);
    color: rgba(235, 235, 245, 0.34);
}

QPushButton.ListItem {
    background: transparent;
    color: #f5f5f7;
    border: none;
    border-radius: 7px;
    padding: 4px 8px;
    text-align: left;
    font-size: 11px;
}

QPushButton.ListItem:hover {
    background-color: rgba(255, 255, 255, 0.12);
}

QPushButton.ListItem[connected="true"] {
    background-color: rgba(10, 132, 255, 0.24);
    color: #64d2ff;
    font-weight: 600;
}

QPushButton.PrimaryBtn {
    background-color: #0a84ff;
    color: #ffffff;
    border: none;
    border-radius: 9px;
    padding: 7px 14px;
    font-weight: 600;
    font-size: 11.5px;
}

QPushButton.PrimaryBtn:hover {
    background-color: #3399ff;
}

QSlider::groove:horizontal {
    height: 18px;
    background: rgba(255, 255, 255, 0.14);
    border-radius: 9px;
}

QSlider::sub-page:horizontal {
    background: rgba(255, 255, 255, 0.90);
    border-radius: 9px;
}

QSlider::handle:horizontal {
    background: #ffffff;
    border: 1px solid rgba(0, 0, 0, 0.18);
    width: 18px;
    height: 18px;
    margin: 0px;
    border-radius: 9px;
}

QComboBox {
    background-color: rgba(255, 255, 255, 0.10);
    color: #f5f5f7;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 7px;
    padding: 4px 24px 4px 8px;
    min-height: 20px;
    font-size: 11px;
}

QComboBox:hover {
    background-color: rgba(255, 255, 255, 0.15);
    border-color: rgba(255, 255, 255, 0.24);
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 22px;
    border: none;
    background: transparent;
}

QComboBox::down-arrow {
    image: none;
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid rgba(245, 245, 247, 0.85);
    margin-right: 6px;
}

QComboBox QAbstractItemView,
QListWidget#ComboOverlayPopup {
    background-color: #24242b;
    color: #f5f5f7;
    border: 1px solid rgba(255, 255, 255, 0.22);
    border-radius: 8px;
    padding: 4px;
    outline: 0px;
    selection-background-color: #0a84ff;
    selection-color: #ffffff;
}

QComboBox QAbstractItemView::item,
QListWidget#ComboOverlayPopup::item {
    min-height: 24px;
    padding: 4px 10px;
    border-radius: 5px;
    color: #f5f5f7;
    background-color: transparent;
}

QComboBox QAbstractItemView::item:hover,
QComboBox QAbstractItemView::item:selected,
QListWidget#ComboOverlayPopup::item:hover,
QListWidget#ComboOverlayPopup::item:selected {
    background-color: #0a84ff;
    color: #ffffff;
}

QProgressBar {
    background-color: rgba(255, 255, 255, 0.12);
    border: none;
    border-radius: 3px;
    height: 6px;
    text-align: center;
}

QProgressBar::chunk {
    background-color: #64d2ff;
    border-radius: 3px;
}

QProgressBar#WarnBar::chunk {
    background-color: #ff9f0a;
}

QProgressBar#CritBar::chunk {
    background-color: #ff453a;
}

QProgressBar#GoodBar::chunk {
    background-color: #30d158;
}

QCheckBox {
    color: #f5f5f7;
    spacing: 6px;
    font-size: 11px;
}

QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid rgba(255, 255, 255, 0.28);
    background: rgba(255, 255, 255, 0.08);
}

QCheckBox::indicator:checked {
    background-color: #0a84ff;
    border-color: #0a84ff;
}

QSpinBox {
    background-color: rgba(255, 255, 255, 0.10);
    color: #f5f5f7;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 6px;
    padding: 2px 5px;
    font-size: 10.5px;
}

QMenu {
    background-color: rgba(30, 30, 36, 248);
    color: #f5f5f7;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 10px;
    padding: 4px;
    font-size: 11.5px;
}

QMenu::item {
    padding: 6px 14px;
    border-radius: 6px;
}

QMenu::item:selected {
    background-color: #0a84ff;
    color: #ffffff;
}

QPushButton.LeaveTile {
    background-color: rgba(255, 255, 255, 0.07);
    color: #f5f5f7;
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 12px;
    padding: 10px 8px;
    font-family: "Inter", "Font Awesome 6 Free Solid", sans-serif;
    font-size: 11.5px;
    font-weight: 600;
}

QPushButton.LeaveTile:hover {
    background-color: rgba(10, 132, 255, 0.30);
    border: 1px solid rgba(100, 210, 255, 0.55);
}

QPushButton.LeaveTile[danger="true"]:hover {
    background-color: rgba(255, 69, 58, 0.35);
    border: 1px solid rgba(255, 69, 58, 0.75);
}
"""


class AutoHeightStack(QStackedWidget):
    """QStackedWidget qui adopte exactement la hauteur de l'onglet actif (zéro scrollbar)."""

    def sizeHint(self) -> QSize:
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        w = self.currentWidget()
        return w.minimumSizeHint() if w is not None else super().minimumSizeHint()

