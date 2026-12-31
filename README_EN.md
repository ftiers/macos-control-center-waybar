# macOS Control Center for Waybar

[![Version](https://img.shields.io/badge/version-1.8.6-blue.svg)](#)
[![CI](https://github.com/ftiers/macos-control-center-waybar/actions/workflows/ci.yml/badge.svg)](https://github.com/ftiers/macos-control-center-waybar/actions)
[![Upstream Watch](https://github.com/ftiers/macos-control-center-waybar/actions/workflows/upstream-watch.yml/badge.svg)](https://github.com/ftiers/macos-control-center-waybar/actions/workflows/upstream-watch.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](#)
[![PyQt6](https://img.shields.io/badge/UI-PyQt6-41CD52.svg)](#)
[![Languages](https://img.shields.io/badge/i18n-FR%20%7C%20EN%20%7C%20ES%20%7C%20DE%20%7C%20IT-orange.svg)](#multilingual--i18n)

> 🌐 **Language:** [🇫🇷 Français](README.md) | **🇬🇧 English**

A **macOS-style Control Center mega-plugin** for **Waybar** (Wayland: `labwc`, Sway, Hyprland…) combining everything in a single customizable module: **Wi-Fi**, **Bluetooth & HFP/A2DP audio profiles**, **Sound & Mic**, **Multi-display (brightness, resolution & Hz)**, **CPU / RAM / Temperatures / Fan**, **Dell battery charge modes**, **Real-time automation**, **Built-in standalone notifications**, and a **5-language UI**.

> 📖 **Detailed manuals:** [Full User Manual in English](docs/MANUAL_EN.md) • [Manuel complet en Français](docs/MANUAL_FR.md)

---

## ✨ Key Features

| Category | Features |
|---|---|
| **Unified Waybar module** | **High-speed snapshot** architecture (`macos-cc-automator` → `/run/user/$UID/macos-cc-state.json`) + direct `busctl` D-Bus (**28× faster** than `powerprofilesctl`), replacing `backlight`, `pulseaudio`, `cpu`, `power-profiles-daemon`, and `battery` with one color-coded block (full or **compact icon-only** mode), **Caffeine / Pomodoro / DND** indicators, dynamic icons, and detailed tooltip. |
| **Wi-Fi (`nmcli`)** | ON/OFF toggle, SSID & signal strength, expandable list with **WPA2/WPA3 password prompt**, **Disconnect** / **Forget** buttons, and scan. |
| **Bluetooth & BT Audio** | ON/OFF, **BT device battery %**, **multi-headset selector**, and quick `Hi-Fi (A2DP)` ↔ `Audio + Mic (HFP)` switching, plus pairing new devices (`+ New`). |
| **Sound & Mic (`wpctl`/`pactl`)** | **Throttled sliders (55 ms)** for Volume (`0–120%`) and Mic (`0–150%`) + Mute, output/input selectors (moves active streams). |
| **Media, DND, Caffeine & Night Light** | **Do Not Disturb** (`dunstctl`/`makoctl` sync), **Caffeine** (`systemd-inhibit` + duration picker + `` icon in Waybar), **Night Light** (`wlsunset`/`gammastep`), and **MPRIS media controls** (`playerctl`) shown automatically when a player is active. |
| **Multi-display (`busctl`/`wlr-randr`)** | Native brightness slider (no `brightnessctl` needed), quick `60/48 Hz` toggle, **per-output resolution + refresh rate selector** (internal `eDP-1` and external `HDMI`/`DP`). |
| **Lid-close & Power** | Separate `systemd-logind` lid behavior (**battery** / **AC** / **external display**) + embedded Power / Session page (**Lock**, **Suspend**, **Hibernate**, **Logout**, **Reboot**, **Shutdown**). |
| **Battery & CPU Profile** | Full telemetry (Watts, Volts, Amps, Wh/mAh, time remaining, temperature, health %, cycles), CPU profiles (`power-profiles-daemon`), and **multi-brand `BAT*`** helper script (**Eco 50–80%**, **Normal 75–80%**, **Travel 95–100%**). |
| **System Monitor** | `hwmon` sensors (`CPU`, `NVMe`, `Wi-Fi`, `RAM`, `Chassis`, `Fan RPM`, throttles), `/` disk usage, Top 5 CPU & Top 5 RAM processes. |
| **Automation (0% CPU)** | Event-driven `systemd --user` daemon (`udevadm` + `pactl subscribe`): applies your rules on AC plug/unplug **and** Bluetooth headset connection (global or per-headset). |
| **Standalone Notifications** | Uses the system notification daemon if available, or spawns up to **4 stackable macOS-style PyQt6 toasts** when no `org.freedesktop.Notifications` daemon is installed. |
| **No-scrollbar UI & 5 languages** | 5 compact tabs (`Control`, `System`, `Auto`, `Config`, `Help`), automatic OS locale detection (**FR, EN, ES, DE, IT**). |

---

## 📦 Requirements

* **Linux + Wayland** (`labwc`, Sway, Hyprland…) with **Waybar**
* **Python 3.10+** and **PyQt6**
* **PipeWire / WirePlumber** (`wpctl`, `pactl`)
* **NetworkManager** (`nmcli`) & **BlueZ** (`bluetoothctl`)
* **wlr-randr** (for multi-display & refresh rate management)
* **power-profiles-daemon** (`powerprofilesctl`, optional)
* **Font Awesome 6 Free Solid** font (or Font Awesome 5/6)

### Installing system packages

```bash
# Debian / Ubuntu
sudo apt install python3-pyqt6 waybar wireplumber pulseaudio-utils network-manager bluez wlr-randr power-profiles-daemon fonts-font-awesome

# Arch Linux
sudo pacman -S python-pyqt6 waybar wireplumber libpulse networkmanager bluez-utils wlr-randr power-profiles-daemon ttf-font-awesome

# Fedora
sudo dnf install python3-pyqt6 waybar wireplumber pulseaudio-utils NetworkManager bluez wlr-randr power-profiles-daemon fontawesome-fonts
```

---

## 🚀 Quick Install

```bash
git clone https://github.com/ftiers/macos-control-center-waybar.git
cd macos-control-center-waybar
chmod +x install.sh uninstall.sh
```

### Option 1 — Turnkey install on a fresh PC (dependencies + Waybar + compositor + `Super+C` + battery + lid control)
```bash
./install.sh --install-deps --all
```

### Option 2 — Without reinstalling system packages
```bash
./install.sh --all
```

### Option 3 — Minimal install (leaves Waybar and labwc untouched)
```bash
./install.sh
```
*(Add `--dev` to install symlinks pointing directly to `src/*.py`.)*
Then manually add the snippets from [`examples/waybar-config.jsonc`](examples/waybar-config.jsonc), [`examples/waybar-style.css`](examples/waybar-style.css), and [`examples/labwc-rc.xml`](examples/labwc-rc.xml).

---

## ⚙️ Wayland Compositor Configuration

### `labwc` (`~/.config/labwc/rc.xml`)
Opens the panel and toast notifications borderless, **always directly below Waybar** (even in multi-monitor setups):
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
*(Adjust `x = screen_width - 560 - 8` and `y = waybar_height + 4` if your display width differs from 1920 px.)*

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

## 🗂️ Project Structure

```text
macos-control-center-waybar/
├── src/
│   ├── i18n.py                # Translations FR / EN / ES / DE / IT (260 keys)
│   ├── telemetry.py           # sysfs, procfs, nmcli, bluez, pactl, wpctl, wlr-randr, busctl engine
│   ├── telemetry_icons.py     # Dynamic FA6 icon & color helpers (brightness, volume)
│   ├── waybar_module.py       # Waybar JSON module + Pango markup + scroll actions
│   ├── ui_style.py            # Qt stylesheet (QSS) and AutoHeightStack widget
│   ├── control_center_ui.py   # PyQt6 5-tab no-scrollbar UI
│   ├── power_automator.py     # systemd --user daemon (udevadm + pactl subscribe)
│   └── notifier.py            # Standalone macOS-style PyQt6 toasts
├── scripts/
│   └── dell-battery-mode      # Optional battery charge threshold helper (50-80 / 75-80 / 95-100)
├── examples/                  # Waybar, CSS, labwc, and config.json examples
├── docs/
│   ├── MANUAL_FR.md           # Full User Manual (FR)
│   └── MANUAL_EN.md           # Full User Manual (EN)
├── install.sh                 # Full installer
├── uninstall.sh               # Clean uninstaller
└── LICENSE                    # MIT
```

---

## 🌍 Multilingual / i18n

The language is automatically detected from the system locale (`LC_ALL`, `LC_MESSAGES`, `LANGUAGE`, `LANG`):
* `fr` — Français
* `en` — English (default fallback)
* `es` — Español
* `de` — Deutsch
* `it` — Italiano

You can also override the language in **`⚙ Config` tab → `Language`**.

---

## 🔍 Automated Dependency & Module Watch (GitHub Actions)

A weekly workflow ([`upstream-watch.yml`](.github/workflows/upstream-watch.yml), every Monday at 09:00 UTC):
* Checks new releases of **PyQt6**, **Waybar**, **labwc**, **WirePlumber**, **PipeWire**, **BlueZ**, **playerctl**, and **Font Awesome** against [`.github/upstream-baseline.json`](.github/upstream-baseline.json).
* Scans release notes for sensitive keywords (*breaking*, *deprecated*, *removed*, *windowRule*, *rc.xml*, *wpctl*, *pactl*, *json*…).
* Live-tests compatibility against the **latest PyQt6 release** (syntax, i18n parity, `offscreen` UI smoke test).
* **Automatically opens or updates a single GitHub Issue** (`upstream-watch` label) listing which files to adapt if a change or incompatibility is detected.

[Dependabot](.github/dependabot.yml) also checks GitHub Actions updates weekly.

---

## 🧹 Uninstallation

```bash
# Simple uninstall (keeps your configs)
./uninstall.sh

# Uninstall + restore Waybar/labwc backups and remove the battery helper
./uninstall.sh --restore
```

---

## 👤 Author & License

Developed by **Evolys** ([nevolys.fr](https://nevolys.fr) · [contact@nevolys.fr](mailto:contact@nevolys.fr) · [@ftiers](https://github.com/ftiers)) — released under the [MIT](LICENSE) license.
