#!/usr/bin/env bash
# Script d'installation — Centre de Contrôle macOS pour Waybar (v1.8.6)
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${HOME}/.local/share/control-center-plugin"
BIN_DIR="${HOME}/.local/bin"
APP_MENU_DIR="${HOME}/.local/share/applications"
SYSTEMD_USER_DIR="${HOME}/.config/systemd/user"
CONFIG_DIR="${HOME}/.config/control-center-plugin"
WAYBAR_DIR="${HOME}/.config/waybar"

INSTALL_DEPS=0
INSTALL_DELL=0
INSTALL_LID=0
DEV_SYMLINK=0
CONFIGURE_WAYBAR=0
CONFIGURE_COMPOSITOR=0
ADD_KEYBIND=0

usage() {
    cat <<EOF
Usage: ./install.sh [options]

Options:
  --install-deps           Installe automatiquement les prérequis + wlsunset & playerctl (apt/pacman/dnf)
  --configure-waybar       Intègre le méga-plugin dans ~/.config/waybar/ (avec backup)
  --configure-compositor   Configure automatiquement labwc, Hyprland ou Sway (position dynamique selon Waybar)
  --configure-labwc        Alias de --configure-compositor
  --add-keybind            Ajoute le raccourci clavier Super+C (labwc / Hyprland / Sway)
  --with-dell-battery      Installe /usr/local/bin/dell-battery-mode (multi-marques BAT*) + règle sudoers
  --with-lid-control       Installe /usr/local/bin/macos-cc-lid-mode (capot fermé logind) + règle sudoers
  --dev                    Installe des liens symboliques vers src/*.py au lieu de copier (sync immédiate)
  --all                    Active toutes les options ci-dessus (sauf --install-deps et --dev)
  -h, --help               Affiche cette aide
EOF
}

for arg in "$@"; do
    case "$arg" in
        --install-deps)         INSTALL_DEPS=1 ;;
        --configure-waybar)     CONFIGURE_WAYBAR=1 ;;
        --configure-compositor) CONFIGURE_COMPOSITOR=1 ;;
        --configure-labwc)      CONFIGURE_COMPOSITOR=1 ;;
        --add-keybind)          ADD_KEYBIND=1 ;;
        --with-dell-battery)    INSTALL_DELL=1 ;;
        --with-lid-control)     INSTALL_LID=1 ;;
        --dev)                  DEV_SYMLINK=1 ;;
        --all)
            CONFIGURE_WAYBAR=1
            CONFIGURE_COMPOSITOR=1
            ADD_KEYBIND=1
            INSTALL_DELL=1
            INSTALL_LID=1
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
if [[ "$INSTALL_DEPS" -eq 1 ]]; then
    if command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update
        sudo apt-get install -y python3-pyqt6 waybar wireplumber pulseaudio-utils network-manager bluez wlr-randr power-profiles-daemon fonts-font-awesome wlsunset playerctl || true
    elif command -v pacman >/dev/null 2>&1; then
        sudo pacman -S --needed python-pyqt6 waybar wireplumber libpulse networkmanager bluez-utils wlr-randr power-profiles-daemon ttf-font-awesome wlsunset playerctl || true
    elif command -v dnf >/dev/null 2>&1; then
        sudo dnf install -y python3-pyqt6 waybar wireplumber pulseaudio-utils NetworkManager bluez wlr-randr power-profiles-daemon fontawesome-fonts wlsunset playerctl || true
    fi
fi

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
    echo "⚠ Dépendances manquantes : ${MISSING[*]}"
    echo "  Astuce : relance avec ./install.sh --install-deps --all pour les installer automatiquement."
else
    echo "✔ Toutes les dépendances principales sont présentes."
fi

OPT_MISSING=()
command -v wlsunset >/dev/null 2>&1 || command -v gammastep >/dev/null 2>&1 || OPT_MISSING+=("wlsunset (Mode Nuit)")
command -v playerctl >/dev/null 2>&1 || OPT_MISSING+=("playerctl (Média MPRIS)")
if [[ ${#OPT_MISSING[@]} -gt 0 ]]; then
    echo "ℹ Optionnels absents (désactivés proprement dans l'UI) : ${OPT_MISSING[*]}"
fi

echo ""
echo "=== [2/5] Installation des fichiers dans ${APP_DIR} ==="
mkdir -p "$APP_DIR" "$BIN_DIR" "$APP_MENU_DIR" "$SYSTEMD_USER_DIR" "$CONFIG_DIR"
if [[ "$DEV_SYMLINK" -eq 1 ]]; then
    rm -f "$APP_DIR/"*.py
    for f in "${REPO_DIR}/src/"*.py; do
        ln -sf "$f" "${APP_DIR}/$(basename "$f")"
    done
    echo "✔ Mode dev : liens symboliques créés vers ${REPO_DIR}/src/*.py"
else
    rm -f "$APP_DIR/"*.py
    cp -f "${REPO_DIR}/src/"*.py "$APP_DIR/"
    chmod +x "$APP_DIR/"*.py
fi

ln -sf "${APP_DIR}/waybar_module.py" "${BIN_DIR}/macos-cc-waybar"
ln -sf "${APP_DIR}/control_center_ui.py" "${BIN_DIR}/control-center-plugin"
ln -sf "${APP_DIR}/power_automator.py" "${BIN_DIR}/macos-cc-automator"

cat <<EOF > "${APP_MENU_DIR}/control-center-plugin.desktop"
[Desktop Entry]
Type=Application
Name=Centre de Contrôle nEVOLYS
Name[en]=nEVOLYS Control Center
Comment=Wi-Fi, Bluetooth, Audio/Mic, Displays, CPU/RAM/Fan & Power Automation
Exec=${BIN_DIR}/control-center-plugin --toggle
Icon=preferences-system
Terminal=false
Categories=System;Settings;
EOF
echo "✔ Lanceurs installés dans ${BIN_DIR} et menu Applications."

echo ""
echo "=== [3/5] Activation du daemon d'automatisation (systemd --user) ==="
cat <<EOF > "${SYSTEMD_USER_DIR}/macos-cc-automator.service"
[Unit]
Description=Centre de Contrôle nEVOLYS — AC/Battery & Bluetooth Audio Automator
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

cat <<EOF > "${SYSTEMD_USER_DIR}/macos-cc-ui.service"
[Unit]
Description=Centre de Contrôle nEVOLYS — Resident UI Daemon (instant open)
After=graphical-session.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 ${APP_DIR}/control_center_ui.py --daemon
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload || true
    systemctl --user enable --now macos-cc-ui.service || true
    echo "✔ Service macos-cc-ui.service activé (ouverture instantanée via socket UNIX)."
fi

if [[ ! -f "${CONFIG_DIR}/config.json" ]]; then
    cp "${REPO_DIR}/examples/config.example.json" "${CONFIG_DIR}/config.json"
    echo "✔ Configuration initiale créée : ${CONFIG_DIR}/config.json"
fi

echo ""
echo "=== [4/5] Intégration Waybar & Compositeur Wayland (labwc / Hyprland / Sway) ==="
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
    echo "ℹ Pour intégrer à Waybar automatiquement, relance avec --configure-waybar."
fi

if [[ "$CONFIGURE_COMPOSITOR" -eq 1 || "$ADD_KEYBIND" -eq 1 ]]; then
    python3 - <<PY
import json, re, shutil, subprocess
from pathlib import Path

configure_comp = bool(${CONFIGURE_COMPOSITOR})
add_keybind = bool(${ADD_KEYBIND})
bin_path = "${BIN_DIR}/control-center-plugin"
home = Path.home()

# 1. Lecture dynamique de la hauteur & position réelle de Waybar
wb_height = 28
wb_pos = "top"
wb_cfg = home / ".config/waybar/config.jsonc"
if wb_cfg.is_file():
    try:
        raw = wb_cfg.read_text(encoding="utf-8")
        # Retire commentaires JSONC basiques //
        clean = re.sub(r"//.*", "", raw)
        data = json.loads(clean)
        if isinstance(data, list) and data:
            data = data[0]
        if isinstance(data, dict):
            wb_height = int(data.get("height", 28) or 28)
            wb_pos = str(data.get("position", "top")).lower()
    except Exception:
        pass

# 2. Détection dynamique de l'écran principal & résolution via wlr-randr
out_name = "eDP-1"
out_w, out_h = 1920, 1080
try:
    wlr = subprocess.check_output(["wlr-randr"], text=True, stderr=subprocess.DEVNULL, timeout=2)
    cur = None
    for line in wlr.splitlines():
        if line and not line.startswith(" "):
            cur = line.split()[0]
        elif cur and "current" in line:
            m = re.search(r"(\d+)x(\d+)\s+px", line)
            if m:
                if cur.startswith("eDP") or out_name == "eDP-1":
                    out_name = cur
                    out_w, out_h = int(m.group(1)), int(m.group(2))
                    if cur.startswith("eDP"):
                        break
except Exception:
    pass

x_panel = max(0, out_w - 560 - 8)
x_toast = max(0, out_w - 356 - 8)
y_panel = (wb_height + 4) if wb_pos == "top" else max(0, out_h - 520 - wb_height - 4)
y_toast = (wb_height + 6) if wb_pos == "top" else max(0, out_h - 90 - wb_height - 6)

# 3. labwc
labwc_rc = home / ".config/labwc/rc.xml"
if labwc_rc.is_file():
    shutil.copy2(labwc_rc, str(labwc_rc) + ".bak-pre-cc")
    txt = labwc_rc.read_text(encoding="utf-8")
    if configure_comp and "*macOS*" not in txt:
        rules = f"""    <windowRule title="*macOS*" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
      <action name="MoveToOutput" output="{out_name}" />
      <action name="MoveTo" x="{x_panel}" y="{y_panel}" />
    </windowRule>
    <windowRule title="macos-cc-toast*" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
      <action name="MoveToOutput" output="{out_name}" />
      <action name="MoveTo" x="{x_toast}" y="{y_toast}" />
    </windowRule>"""
        if "<windowRules>" in txt:
            txt = txt.replace("</windowRules>", rules + "\n  </windowRules>", 1)
        elif "</labwc_config>" in txt:
            txt = txt.replace("</labwc_config>", f"  <windowRules>\n{rules}\n  </windowRules>\n\n</labwc_config>", 1)
        print(f"✔ labwc configuré ({out_name}: x={x_panel}, y={y_panel}, waybar={wb_pos} {wb_height}px).")
    if add_keybind and "control-center-plugin" not in txt and "</keyboard>" in txt:
        kb = f"""    <keybind key="W-c">
      <action name="Execute" command="{bin_path} --toggle" />
    </keybind>"""
        txt = txt.replace("</keyboard>", kb + "\n  </keyboard>", 1)
        print("✔ Raccourci labwc Super+C (W-c) ajouté.")
    labwc_rc.write_text(txt, encoding="utf-8")
    subprocess.run(["labwc", "--reconfigure"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

# 4. Hyprland
hypr_cfg = home / ".config/hypr/hyprland.conf"
if hypr_cfg.is_file():
    shutil.copy2(hypr_cfg, str(hypr_cfg) + ".bak-pre-cc")
    txt = hypr_cfg.read_text(encoding="utf-8")
    block = ""
    if configure_comp and "control-center-plugin" not in txt:
        block += (
            f"\n# control-center-plugin\n"
            f"windowrulev2 = float, class:^(control-center-plugin)$\n"
            f"windowrulev2 = move 100%-568 {y_panel}, class:^(control-center-plugin)$\n"
            f"windowrulev2 = pin, class:^(control-center-plugin)$\n"
            f"windowrulev2 = float, class:^(macos-cc-toast)$\n"
            f"windowrulev2 = nofocus, class:^(macos-cc-toast)$\n"
            f"windowrulev2 = move 100%-364 {y_toast}, class:^(macos-cc-toast)$\n"
        )
        print(f"✔ Hyprland configuré (y={y_panel}, waybar={wb_pos} {wb_height}px).")
    if add_keybind and f"{bin_path} --toggle" not in txt:
        block += f"bind = SUPER, C, exec, {bin_path} --toggle\n"
        print("✔ Raccourci Hyprland Super+C ajouté.")
    if block:
        hypr_cfg.write_text(txt + block, encoding="utf-8")

# 5. Sway
sway_cfg = home / ".config/sway/config"
if sway_cfg.is_file():
    shutil.copy2(sway_cfg, str(sway_cfg) + ".bak-pre-cc")
    txt = sway_cfg.read_text(encoding="utf-8")
    block = ""
    if configure_comp and "control-center-plugin" not in txt:
        block += (
            f"\n# control-center-plugin\n"
            f'for_window [app_id="control-center-plugin"] floating enable, border none, move position {x_panel} {y_panel}\n'
            f'for_window [app_id="macos-cc-toast"] floating enable, border none, move position {x_toast} {y_toast}\n'
        )
        print(f"✔ Sway configuré (x={x_panel}, y={y_panel}, waybar={wb_pos} {wb_height}px).")
    if add_keybind and f"{bin_path} --toggle" not in txt:
        block += f"bindsym $mod+c exec {bin_path} --toggle\n"
        print("✔ Raccourci Sway $mod+c ajouté.")
    if block:
        sway_cfg.write_text(txt + block, encoding="utf-8")
PY
fi

echo ""
echo "=== [5/5] Helpers optionnels (batterie multi-marques & capot fermé) ==="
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
fi

if [[ "$INSTALL_LID" -eq 1 ]]; then
    CURRENT_USER="$(id -un)"
    sudo install -m 0755 -o root -g root "${REPO_DIR}/scripts/macos-cc-lid-mode" /usr/local/bin/macos-cc-lid-mode
    TMP_SUDOERS="$(mktemp)"
    cat <<EOF > "$TMP_SUDOERS"
${CURRENT_USER} ALL=(root) NOPASSWD: /usr/local/bin/macos-cc-lid-mode
EOF
    chmod 0440 "$TMP_SUDOERS"
    sudo visudo -cf "$TMP_SUDOERS"
    sudo install -m 0440 -o root -g root "$TMP_SUDOERS" /etc/sudoers.d/macos-cc-lid-mode
    rm -f "$TMP_SUDOERS"
    echo "✔ macos-cc-lid-mode et règle sudoers installés pour ${CURRENT_USER}."
fi

echo ""
echo "✔ Installation terminée ! Lance : ${BIN_DIR}/control-center-plugin --toggle"
