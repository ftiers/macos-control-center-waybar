#!/usr/bin/env bash
# Désinstallation propre — Centre de Contrôle macOS pour Waybar (v1.5.0)
set -euo pipefail

RESTORE=0
for arg in "$@"; do
    case "$arg" in
        --restore) RESTORE=1 ;;
        -h|--help)
            echo "Usage: ./uninstall.sh [--restore]"
            echo "  --restore   Restaure aussi les sauvegardes Waybar/labwc et retire dell-battery-mode (sudo)"
            exit 0
            ;;
    esac
done

systemctl --user disable --now macos-cc-automator.service macos-cc-ui.service 2>/dev/null || true
rm -f "${HOME}/.config/systemd/user/macos-cc-automator.service" \
      "${HOME}/.config/systemd/user/macos-cc-ui.service"
systemctl --user daemon-reload 2>/dev/null || true

rm -rf "${HOME}/.local/share/control-center-plugin"
rm -f "${HOME}/.local/bin/macos-cc-waybar" \
      "${HOME}/.local/bin/control-center-plugin" \
      "${HOME}/.local/bin/macos-cc-automator" \
      "${HOME}/.local/share/applications/control-center-plugin.desktop"

if [[ "$RESTORE" -eq 1 ]]; then
    for f in "${HOME}/.config/waybar/config.jsonc" "${HOME}/.config/waybar/style.css" "${HOME}/.config/labwc/rc.xml"; do
        if [[ -f "${f}.bak-pre-cc" ]]; then
            cp -a "${f}.bak-pre-cc" "$f"
            echo "✔ Restauré : $f"
        fi
    done
    pkill -SIGUSR2 waybar 2>/dev/null || true
    labwc --reconfigure 2>/dev/null || true
    if [[ -f /etc/sudoers.d/dell-battery-mode || -f /usr/local/bin/dell-battery-mode ]]; then
        sudo rm -f /etc/sudoers.d/dell-battery-mode /usr/local/bin/dell-battery-mode
        echo "✔ dell-battery-mode et règle sudoers supprimés."
    fi
    if [[ -f /etc/sudoers.d/macos-cc-lid-mode || -f /usr/local/bin/macos-cc-lid-mode || -f /etc/systemd/logind.conf.d/99-macos-cc-lid.conf ]]; then
        sudo rm -f /etc/sudoers.d/macos-cc-lid-mode /usr/local/bin/macos-cc-lid-mode /etc/systemd/logind.conf.d/99-macos-cc-lid.conf
        sudo systemctl kill -s HUP systemd-logind 2>/dev/null || true
        echo "✔ macos-cc-lid-mode, sudoers et drop-in logind supprimés."
    fi
fi

echo "✔ Désinstallation terminée."
echo "ℹ Ta configuration personnelle est conservée dans ~/.config/control-center-plugin/config.json."
