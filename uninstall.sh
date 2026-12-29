#!/usr/bin/env bash
# Désinstallation propre — Centre de Contrôle macOS pour Waybar
set -euo pipefail

systemctl --user disable --now macos-cc-automator.service 2>/dev/null || true
rm -f "${HOME}/.config/systemd/user/macos-cc-automator.service"
systemctl --user daemon-reload 2>/dev/null || true

rm -rf "${HOME}/.local/share/macos-control-center"
rm -f "${HOME}/.local/bin/macos-cc-waybar" \
      "${HOME}/.local/bin/macos-control-center" \
      "${HOME}/.local/bin/macos-cc-automator" \
      "${HOME}/.local/share/applications/macos-control-center.desktop"

echo "✔ Fichiers applicatifs supprimés."
echo "ℹ Ta configuration personnelle est conservée dans ~/.config/macos-control-center/config.json (supprime-la si souhaité)."
echo "ℹ Si tu avais utilisé --configure-waybar, une sauvegarde est disponible dans ~/.config/waybar/config.jsonc.bak-pre-cc."
