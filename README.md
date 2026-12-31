# macOS Control Center for Waybar

[![Version](https://img.shields.io/badge/version-1.8.6-blue.svg)](#)
[![CI](https://github.com/ftiers/macos-control-center-waybar/actions/workflows/ci.yml/badge.svg)](https://github.com/ftiers/macos-control-center-waybar/actions)
[![Upstream Watch](https://github.com/ftiers/macos-control-center-waybar/actions/workflows/upstream-watch.yml/badge.svg)](https://github.com/ftiers/macos-control-center-waybar/actions/workflows/upstream-watch.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](#)
[![PyQt6](https://img.shields.io/badge/UI-PyQt6-41CD52.svg)](#)
[![Languages](https://img.shields.io/badge/i18n-FR%20%7C%20EN%20%7C%20ES%20%7C%20DE%20%7C%20IT-orange.svg)](#multilingue--i18n)

> 🌐 **Langue :** **🇫🇷 Français** | [🇬🇧 English](README_EN.md)

Un **méga-plugin Centre de Contrôle style macOS** pour **Waybar** (Wayland : `labwc`, Sway, Hyprland…) regroupant en un seul module personnalisable : **Wi-Fi**, **Bluetooth & profils audio HFP/A2DP**, **Son & Micro**, **Multi-écrans (luminosité, résolution & Hz)**, **CPU / RAM / Températures / Ventilateur**, **Modes de charge batterie Dell**, **Automatisation temps réel**, **Notifications intégrées autonomes** et **Interface 5 langues**.

> 📖 **Manuels détaillés :** [Manuel complet en Français](docs/MANUAL_FR.md) • [Full User Manual in English](docs/MANUAL_EN.md)

---

## ✨ Fonctionnalités principales

| Catégorie | Fonctionnalités |
|---|---|
| **Barre Waybar unifiée** | Architecture **snapshot haute vitesse** (`macos-cc-automator` → `/run/user/$UID/macos-cc-state.json`) + `busctl` D-Bus direct (**×28 plus rapide** que `powerprofilesctl`), remplace `backlight`, `pulseaudio`, `cpu`, `power-profiles-daemon` et `battery` par un seul bloc coloré (mode complet ou **compact icônes seules**), indicateurs **Caféine / Pomodoro / DND**, icônes dynamiques et infobulle détaillée. |
| **Wi-Fi (`nmcli`)** | Bouton ON/OFF, SSID & signal, liste dépliable avec **saisie de mot de passe WPA2/WPA3**, boutons **Déconnecter** / **Oublier** et scan. |
| **Bluetooth & Audio BT** | ON/OFF, **% de batterie des appareils BT**, **sélecteur multi-casques** et bascule rapide `Hi-Fi (A2DP)` ↔ `Son + Micro (HFP)`. |
| **Son & Micro (`wpctl`/`pactl`)** | Curseurs **throttlés (55 ms)** Volume (`0–120 %`) et Micro (`0–150 %`) + Mute, sélecteurs de sortie/entrée (déplace les flux actifs). |
| **Média, DND, Caféine & Mode Nuit** | **Ne pas déranger** (synchro `dunstctl`/`makoctl`), **Caféine** (`systemd-inhibit` + icône `` dans Waybar), **Mode Nuit** (`wlsunset`/`gammastep`), et **contrôles MPRIS** (`playerctl`) affichés automatiquement quand un lecteur est actif. |
| **Multi-écrans (`busctl`/`wlr-randr`)** | Curseur luminosité natif (sans `brightnessctl`), bascule rapide `60/48 Hz`, **sélection résolution + fréquence par écran** (interne `eDP-1` et externes `HDMI`/`DP`). |
| **Capot fermé & Power** | Comportement `systemd-logind` séparé (**batterie** / **secteur** / **écran externe**) + barre Power rapide (**Verrouiller**, **Veille**, **Hibernation**, **Déconnexion**, **Redémarrer**, **Éteindre** avec confirmation). |
| **Batterie & Profil CPU** | Télémétrie complète (Watts, Volts, Ampères, Wh/mAh, temps restant, température, santé %, cycles), profils CPU (`power-profiles-daemon`) et script **multi-marques `BAT*`** (**Éco 50–80 %**, **Normal 75–80 %**, **Travel 95–100 %**). |
| **Surveillance Système** | Capteurs `hwmon` (`CPU`, `NVMe`, `Wi-Fi`, `RAM`, `Châssis`, `Ventilateur RPM`, throttles), disque `/`, Top 5 CPU & Top 5 RAM. |
| **Automatisation (0 % CPU)** | Daemon `systemd --user` événementiel (`udevadm` + `pactl subscribe`) : applique vos règles au branchement/débranchement secteur **et** à la connexion d’un casque Bluetooth (globales ou par casque). |
| **Notifications autonomes** | Utilise le daemon système s’il existe, ou génère jusqu'à **4 toasts macOS PyQt6 empilables** si aucun daemon `org.freedesktop.Notifications` n’est installé. |
| **Interface sans scrollbar & 5 langues** | 5 onglets compacts (`Contrôle`, `Système`, `Auto`, `Config`, `Aide`), détection automatique de la locale OS (**FR, EN, ES, DE, IT**). |

---

## 📦 Prérequis

* **Linux + Wayland** (`labwc`, Sway, Hyprland…) avec **Waybar**
* **Python 3.10+** et **PyQt6**
* **PipeWire / WirePlumber** (`wpctl`, `pactl`)
* **NetworkManager** (`nmcli`) & **BlueZ** (`bluetoothctl`)
* **wlr-randr** (pour la gestion multi-écrans & fréquences)
* **power-profiles-daemon** (`powerprofilesctl`, optionnel)
* Police **Font Awesome 6 Free Solid** (ou Font Awesome 5/6)

### Installation des paquets système

```bash
# Debian / Ubuntu
sudo apt install python3-pyqt6 waybar wireplumber pulseaudio-utils network-manager bluez wlr-randr power-profiles-daemon fonts-font-awesome

# Arch Linux
sudo pacman -S python-pyqt6 waybar wireplumber libpulse networkmanager bluez-utils wlr-randr power-profiles-daemon ttf-font-awesome

# Fedora
sudo dnf install python3-pyqt6 waybar wireplumber pulseaudio-utils NetworkManager bluez wlr-randr power-profiles-daemon fontawesome-fonts
```

---

## 🚀 Installation rapide

```bash
git clone https://github.com/ftiers/macos-control-center-waybar.git
cd macos-control-center-waybar
chmod +x install.sh uninstall.sh
```

### Option 1 — Installation clé en main sur un nouveau PC (dépendances + Waybar + compositeur + `Super+C` + batterie + capot fermé)
```bash
./install.sh --install-deps --all
```

### Option 2 — Sans réinstaller les paquets système
```bash
./install.sh --all
```

### Option 3 — Installation minimale (sans toucher à Waybar ni labwc)
```bash
./install.sh
```
*(Ajoutez `--dev` pour installer des liens symboliques vers `src/*.py`.)*
Puis ajoutez manuellement les extraits de [`examples/waybar-config.jsonc`](examples/waybar-config.jsonc), [`examples/waybar-style.css`](examples/waybar-style.css) et [`examples/labwc-rc.xml`](examples/labwc-rc.xml).

---

## ⚙️ Configuration des compositeurs Wayland

### `labwc` (`~/.config/labwc/rc.xml`)
Permet au panneau et aux notifications toast de s’ouvrir sans bordure, **toujours juste sous la Waybar** (même en configuration multi-écrans) :
```xml
<windowRules>
  <windowRule title="*macOS*" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
    <action name="MoveToOutput" output="eDP-1" />
    <action name="MoveTo" x="1352" y="32" />
  </windowRule>
  <windowRule title="macos-cc-toast" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
    <action name="MoveToOutput" output="eDP-1" />
    <action name="MoveTo" x="1556" y="34" />
  </windowRule>
</windowRules>
```
*(Adaptez `x = largeur_écran - 560 - 8` et `y = hauteur_waybar + 4` si votre écran n’est pas en 1920 px.)*

### Hyprland (`~/.config/hypr/hyprland.conf`)
```ini
windowrulev2 = float, class:^(macos-control-center)$
windowrulev2 = move 100%-568 32, class:^(macos-control-center)$
windowrulev2 = pin, class:^(macos-control-center)$
windowrulev2 = float, class:^(macos-cc-toast)$
windowrulev2 = nofocus, class:^(macos-cc-toast)$
windowrulev2 = move 100%-364 34, class:^(macos-cc-toast)$
```

### Sway (`~/.config/sway/config`)
```ini
for_window [app_id="macos-control-center"] floating enable, border none
for_window [app_id="macos-cc-toast"] floating enable, border none
```

---

## 🗂️ Architecture du projet

```text
macos-control-center-waybar/
├── src/
│   ├── i18n.py                # Traductions FR / EN / ES / DE / IT (187 clés)
│   ├── telemetry.py           # Moteur sysfs, procfs, nmcli, bluez, pactl, wpctl, wlr-randr, busctl
│   ├── telemetry_icons.py     # Helpers d'icônes FA6 & couleurs dynamiques (luminosité, volume)
│   ├── waybar_module.py       # Module Waybar JSON + Pango markup + actions molette
│   ├── ui_style.py            # Feuille de style Qt (QSS) et widget AutoHeightStack
│   ├── control_center_ui.py   # Interface PyQt6 5 onglets sans scrollbar
│   ├── power_automator.py     # Daemon systemd --user (udevadm + pactl subscribe)
│   └── notifier.py            # Toasts PyQt6 autonomes style macOS
├── scripts/
│   └── dell-battery-mode      # Helper optionnel seuils de charge Dell (50-80 / 75-80 / 95-100)
├── examples/                  # Exemples Waybar, CSS, labwc et config.json
├── docs/
│   ├── MANUAL_FR.md           # Manuel d'utilisation complet (FR)
│   └── MANUAL_EN.md           # Full User Manual (EN)
├── install.sh                 # Installateur complet
├── uninstall.sh               # Désinstallateur propre
└── LICENSE                    # MIT
```

---

## 🌍 Multilingue / i18n

La langue est détectée automatiquement depuis la locale du système (`LC_ALL`, `LC_MESSAGES`, `LANGUAGE`, `LANG`) :
* `fr` — Français
* `en` — English (repli par défaut)
* `es` — Español
* `de` — Deutsch
* `it` — Italiano

Vous pouvez également forcer une langue dans **Onglet `⚙ Config` → `Langue`**.

---

## 🔍 Veille automatique des prérequis & modules (GitHub Actions)

Un workflow hebdomadaire ([`upstream-watch.yml`](.github/workflows/upstream-watch.yml), chaque lundi à 09:00 UTC) :
* Vérifie les nouvelles versions de **PyQt6**, **Waybar**, **labwc**, **WirePlumber**, **PipeWire**, **BlueZ**, **playerctl** et **Font Awesome** par rapport à [`.github/upstream-baseline.json`](.github/upstream-baseline.json).
* Détecte les mots-clés sensibles (*breaking*, *deprecated*, *removed*, *windowRule*, *rc.xml*, *wpctl*, *pactl*, *json*…) dans les notes de version.
* Teste la compatibilité en direct avec la **dernière version de PyQt6** (syntaxe, parité i18n, smoke test UI `offscreen`).
* **Ouvre ou met à jour automatiquement une seule Issue GitHub** (label `upstream-watch`) indiquant quels fichiers adapter si un changement ou une incompatibilité est détecté.

[Dependabot](.github/dependabot.yml) surveille également les mises à jour de GitHub Actions chaque semaine.

---

## 🧹 Désinstallation

```bash
# Désinstallation simple (garde vos configs)
./uninstall.sh

# Désinstallation + restauration des sauvegardes Waybar/labwc et suppression du helper batterie
./uninstall.sh --restore
```

---

## 👤 Auteur & Licence

Développé par **Evolys** ([nevolys.fr](https://nevolys.fr) · [contact@nevolys.fr](mailto:contact@nevolys.fr) · [@ftiers](https://github.com/ftiers)) — distribué sous licence [MIT](LICENSE).
