#!/usr/bin/env bash
# Script d'installation — Centre de Contrôle macOS pour Waybar (v1.4.0)
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${HOME}/.local/share/macos-control-center"
BIN_DIR="${HOME}/.local/bin"
APP_MENU_DIR="${HOME}/.local/share/applications"
SYSTEMD_USER_DIR="${HOME}/.config/systemd/user"
CONFIG_DIR="${HOME}/.config/macos-control-center"
WAYBAR_DIR="${HOME}/.config/waybar"

INSTALL_DELL=0
CONFIGURE_WAYBAR=0
CONFIGURE_LABWC=0

usage() {
    cat <<EOF
Usage: ./install.sh [options]

Options:
  --configure-waybar   Intègre automatiquement le méga-plugin dans ~/.config/waybar/ (avec backup)
  --configure-labwc    Ajoute les règles de placement sous Waybar dans ~/.config/labwc/rc.xml
  --with-dell-battery  Installe /usr/local/bin/dell-battery-mode + règle sudoers dédiée (nécessite sudo)
  --all                Active toutes les options ci-dessus
  -h, --help           Affiche cette aide
EOF
}

for arg in "$@"; do
    case "$arg" in
        --configure-waybar) CONFIGURE_WAYBAR=1 ;;
        --configure-labwc)  CONFIGURE_LABWC=1 ;;
        --with-dell-battery) INSTALL_DELL=1 ;;
        --all)
            CONFIGURE_WAYBAR=1
            CONFIGURE_LABWC=1
            INSTALL_DELL=1
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Option inconnue : $arg" >&2
            usage
            exit 1
            ;;
    esac
done

echo "=== [1/5] Vérification des dépendances ==="
MISSING=()
for cmd in python3 waybar wpctl pactl nmcli bluetoothctl wlr-randr; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        MISSING+=("$cmd")
    fi
done
if ! python3 -c "import PyQt6.QtWidgets" 2>/dev/null; then
    MISSING+=("python3-pyqt6")
fi

if [[ ${#MISSING[@]} -gt 0 ]]; then
    echo "⚠ Dépendances manquantes ou optionnelles non trouvées : ${MISSING[*]}"
    echo "  Debian/Ubuntu : sudo apt install python3-pyqt6 waybar wireplumber pulseaudio-utils network-manager bluez wlr-randr fonts-font-awesome"
    echo "  Arch Linux    : sudo pacman -S python-pyqt6 waybar wireplumber libpulse networkmanager bluez-utils wlr-randr ttf-font-awesome"
    echo "  Fedora        : sudo dnf install python3-pyqt6 waybar wireplumber pulseaudio-utils NetworkManager bluez wlr-randr fontawesome-fonts"
else
    echo "✔ Toutes les dépendances principales sont présentes."
fi

echo ""
echo "=== [2/5] Installation des fichiers dans ${APP_DIR} ==="
mkdir -p "$APP_DIR" "$BIN_DIR" "$APP_MENU_DIR" "$SYSTEMD_USER_DIR" "$CONFIG_DIR"
cp -f "${REPO_DIR}/src/"*.py "$APP_DIR/"
chmod +x "$APP_DIR/"*.py

ln -sf "${APP_DIR}/waybar_module.py" "${BIN_DIR}/macos-cc-waybar"
ln -sf "${APP_DIR}/control_center_ui.py" "${BIN_DIR}/macos-control-center"
ln -sf "${APP_DIR}/power_automator.py" "${BIN_DIR}/macos-cc-automator"

cat <<EOF > "${APP_MENU_DIR}/macos-control-center.desktop"
[Desktop Entry]
Type=Application
Name=Centre de Contrôle macOS
Name[en]=macOS Control Center
Comment=Wi-Fi, Bluetooth, Audio/Mic, Displays, CPU/RAM/Fan & Power Automation
Exec=${BIN_DIR}/macos-control-center --toggle
Icon=preferences-system
Terminal=false
Categories=System;Settings;
EOF
echo "✔ Lanceurs installés dans ${BIN_DIR} et menu Applications."

echo ""
echo "=== [3/5] Activation du daemon d'automatisation (systemd --user) ==="
cat <<EOF > "${SYSTEMD_USER_DIR}/macos-cc-automator.service"
[Unit]
Description=macOS Control Center — AC/Battery & Bluetooth Audio Automator
After=graphical-session.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 ${APP_DIR}/power_automator.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload || true
    systemctl --user enable --now macos-cc-automator.service || true
    echo "✔ Service macos-cc-automator.service activé."
fi

if [[ ! -f "${CONFIG_DIR}/config.json" ]]; then
    cp "${REPO_DIR}/examples/config.example.json" "${CONFIG_DIR}/config.json"
    echo "✔ Configuration initiale créée : ${CONFIG_DIR}/config.json"
fi

echo ""
echo "=== [4/5] Intégration Waybar & labwc (optionnel) ==="
if [[ "$CONFIGURE_WAYBAR" -eq 1 && -f "${WAYBAR_DIR}/config.jsonc" ]]; then
    if [[ -f "${WAYBAR_DIR}/style.css" ]] && ! grep -q "#custom-control-center" "${WAYBAR_DIR}/style.css"; then
        cp -a "${WAYBAR_DIR}/style.css" "${WAYBAR_DIR}/style.css.bak-pre-cc"
        cat "${REPO_DIR}/examples/waybar-style.css" >> "${WAYBAR_DIR}/style.css"
    fi
    python3 - <<PY
import sys
sys.path.insert(0, "${APP_DIR}")
import telemetry as tm
cfg = tm.load_config()
tm.apply_waybar_mode(unified=True, interval=cfg.get("refresh_interval", 3))
PY
    echo "✔ Waybar configurée et rechargée."
else
    echo "ℹ Pour intégrer à Waybar automatiquement, relance avec --configure-waybar (ou vois examples/waybar-config.jsonc)."
fi

if [[ "$CONFIGURE_LABWC" -eq 1 && -f "${HOME}/.config/labwc/rc.xml" ]]; then
    if ! grep -q 'title="\*macOS\*"' "${HOME}/.config/labwc/rc.xml"; then
        cp -a "${HOME}/.config/labwc/rc.xml" "${HOME}/.config/labwc/rc.xml.bak-pre-cc"
        python3 - <<'PY'
from pathlib import Path
rc = Path.home() / ".config/labwc/rc.xml"
txt = rc.read_text(encoding="utf-8")
rules = """  <windowRules>
    <windowRule title="*macOS*" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
      <action name="MoveToOutput" output="eDP-1" />
      <action name="MoveTo" x="1352" y="32" />
    </windowRule>
    <windowRule title="macos-cc-toast" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
      <action name="MoveToOutput" output="eDP-1" />
      <action name="MoveTo" x="1556" y="34" />
    </windowRule>
  </windowRules>

</labwc_config>"""
if "<windowRules>" not in txt and "</labwc_config>" in txt:
    rc.write_text(txt.replace("</labwc_config>", rules, 1), encoding="utf-8")
    print("✔ Règles labwc ajoutées.")
else:
    print("ℹ <windowRules> existe déjà dans rc.xml — ajoute manuellement examples/labwc-rc.xml.")
PY
        labwc --reconfigure 2>/dev/null || true
    fi
fi

echo ""
echo "=== [5/5] Support limites de charge batterie Dell (optionnel) ==="
if [[ "$INSTALL_DELL" -eq 1 ]]; then
    CURRENT_USER="$(id -un)"
    sudo install -m 0755 -o root -g root "${REPO_DIR}/scripts/dell-battery-mode" /usr/local/bin/dell-battery-mode
    TMP_SUDOERS="$(mktemp)"
    cat <<EOF > "$TMP_SUDOERS"
${CURRENT_USER} ALL=(root) NOPASSWD: /usr/local/bin/dell-battery-mode normal, /usr/local/bin/dell-battery-mode dock, /usr/local/bin/dell-battery-mode eco, /usr/local/bin/dell-battery-mode travel, /usr/local/bin/dell-battery-mode full, /usr/local/bin/dell-battery-mode status
EOF
    chmod 0440 "$TMP_SUDOERS"
    sudo visudo -cf "$TMP_SUDOERS"
    sudo install -m 0440 -o root -g root "$TMP_SUDOERS" /etc/sudoers.d/dell-battery-mode
    rm -f "$TMP_SUDOERS"
    echo "✔ dell-battery-mode et règle sudoers installés pour ${CURRENT_USER}."
else
    echo "ℹ Optionnel (PC portables Dell) : relance avec --with-dell-battery pour activer les modes Éco/Normal/Travel sans mot de passe."
fi

echo ""
echo "✔ Installation terminée ! Lance : ${BIN_DIR}/macos-control-center --toggle"
