# User Manual — macOS Control Center for Waybar

Version **1.8.6**

---

## 1. Waybar Interactions

| Action | Behavior |
|---|---|
| **Left click** | Toggle Control Center window open / closed |
| **Right click** | Open the **`⚙ Config`** tab directly |
| **Scroll wheel** | Adjust **Volume** (or **Brightness**, configurable in `Config`) |
| **Hover** | Full system tooltip (Wi-Fi, Bluetooth, Display, Audio/Mic, CPU/RAM/Fan, full Battery stats) |
| **`Escape` key** | Close the Control Center window |

### Dynamic Bar Icons

* **Brightness**: `` (≤ 20%, night gray) → `` (21–49%, light gray) → `` (50–79%, white) → `` (80–100%, gold)
* **Sound**: `` (muted) • `` (0%) • `` (1–49%) • `` (50–79% white, 80–100% blue, > 100% orange boost)
* **Battery**:
  * Status: `` charging • `` discharging • `` plugged / at charge threshold
  * Level: 5-step icon (`` → `` → `` → `` → ``)
  * Color: **Green** Eco (`50–80%`), **Blue** Normal (`75–80%`), **Orange** Travel (`95–100%`), **Red** critical (discharging ≤ 15%)

---

## 2. The 5 Tabs

### ` Control`
* **Wi-Fi**: One-click ON/OFF toggle + expandable nearby networks list with signal strength, scan button, lock icon, **WPA2/WPA3 password dialog** for new networks, plus **Disconnect** and **Forget** buttons.
* **Bluetooth**: One-click ON/OFF toggle + expandable paired devices list (**live battery %**), **`+ Pair new`** button to **scan and pair new devices**, and **``** button to forget paired devices.
* **Quick Toggles**:
  * **Do Not Disturb (``)**: silences/restores plugin notifications (and syncs `dunstctl`/`makoctl` if installed), showing a purple indicator in Waybar.
  * **Caffeine (``)**: prevents idle lock and automatic suspend via `systemd-inhibit` (`idle:sleep`); **clicking the button opens a duration picker (`30 min`, `1h`, `1h30`, `2h`, `3h`, `4h`, or `∞ Infinite`)**. Clicking while active stops it. Remaining time is shown in Waybar.
  * **Pomodoro (``, optional toggle in `Config`)**: Focus `25 min` / Short Break `5 min` / Long Break `15 min` cycles, Start/Pause/Reset/Skip controls, Waybar countdown, and phase notifications.
  * **Night Light (``)**: toggles blue-light filtering via `wlsunset` or `gammastep` when installed.
* **MPRIS Media Bar** *(shown automatically when `playerctl` detects an active player)*: track/artist display with Previous / Play-Pause / Next controls.
* **Display**:
  * Native brightness slider (`5–100%`) using `systemd-logind` D-Bus (`busctl SetBrightness`, no root needed).
  * Quick `60 Hz / 48 Hz` toggle for internal `eDP-1`.
  * **Per-display selector** (internal & external outputs) + **Resolution & Refresh Rate selector** powered by `wlr-randr`.
* **Sound & Mic**:
  * **Output volume (`0–120%`)** + mute button + output device switcher (moves active streams automatically).
  * **Microphone level (`0–150%`)** + mic mute button + input device switcher (moves active recording streams).
* **Bluetooth Headset Profile Bar** *(shown automatically when a BT audio headset is connected, with a **dropdown selector** when multiple headsets are connected and battery % display)*:
  * **`Hi-Fi (A2DP)`**: high-quality stereo playback (LDAC / AAC / SBC-XQ) while keeping PC mic active.
  * **`Audio + Mic (HFP)`**: call/meeting profile (`mSBC`) switching both output and microphone to the Bluetooth headset.
* **Lid Close Policy (`systemd-logind`)**: in the **` Auto`** tab, configure lid-close behavior independently for **Battery**, **AC Power**, and **External screen / Docked** (`Suspend`, `Hibernate`, `Suspend → Hibernate`, `Lock`, `Do nothing`, `Power off`). *(Run `./install.sh --with-lid-control` for passwordless switching; `systemd-logind` is reloaded via `SIGHUP` without killing your session.)*
* **LXQt-style Power Menu**: at the bottom of **` Control`**, quick **Lock** button plus **`Leave / Power…`** opening a tile-based dialog inspired by `lxqt-leave` (Logout, Lock, Sleep, Hibernate, Reboot, Power off).
* **CPU Profile**: switches `power-profiles-daemon` (`Power Saver`, `Balanced`, `Performance`).
* **Dell Battery Charge Modes**:
  * **Eco (`50–80%`)**: stationary desk use, maximum battery longevity.
  * **Normal (`75–80%`)**: daily use, charges up to 80% whenever below 75%.
  * **Travel (`95–100%`)**: full charge before travel.
* **Live Telemetry**: CPU (% / °C / MHz / RAPL PL1), RAM, Fan RPM / NVMe temp, and real-time Battery stats (Watts, ETA, health %, cycles).

### ` System`
* Full battery specification sheet (mAh, Wh, design capacity, wear %, voltage, current, temperature, manufacture date, model).
* All `hwmon` thermal sensors, CPU throttles, swap usage, `/` disk bar, **Top 5 CPU & Top 5 RAM** processes, and quick system tool launchers.

### ` Auto` (Automation)
Powered by the event-driven `macos-cc-automator.service` user daemon (0% idle CPU):
* **Plugged in (`AC`) & Unplugged (`Battery`) profiles**: set each item (`Battery mode`, `CPU profile`, `Brightness %`, `Hz`, `Sound`, `Wi-Fi`, `Bluetooth`) to **Unchanged** or a target value.
* **Bluetooth Audio (on connect)**: configure default headset profile (`HFP` / `A2DP` / `Unchanged`), automatic output/mic switching, default **mic gain (`100%`)**, and **per-headset overrides**.

### ` Config`
* Toggle every individual item displayed in Waybar, compact icon-only mode, hide fan at 0 RPM, auto-close on blur, scroll wheel target, refresh interval.
* **Unified Mega-Plugin toggle**: replaces redundant Waybar modules with automatic backup (or restores them).
* **Language**: `Auto (OS)` or force `Français`, `English`, `Español`, `Deutsch`, `Italiano`.
* **Notifications**: `Auto (system or built-in)`, `Built-in macOS`, `System only`, or `Disabled`, plus a **`Test`** button.

### ` Help`
* Version, build, runtime stack, live automator daemon status, quick developer shortcuts, and built-in quick guide.

---

## 3. Configuration & Troubleshooting

* Config file: `~/.config/macos-control-center/config.json`
* Development / symlink install mode (`src/*.py` linked directly into `~/.local/share/macos-control-center/`):
  ```bash
  ./install.sh --dev
  ```
* Daemon logs (`macos-cc-automator.service` and `macos-cc-ui.service`):
  ```bash
  journalctl --user -u macos-cc-automator.service -u macos-cc-ui.service -n 50 -f
  ```
* Battery & reliability optimizations since **v1.8.6**:
  * Resident UI daemon (`macos-cc-ui.service`): **0 wakeups/s at idle** (`signal.set_wakeup_fd` + `QSocketNotifier` instead of a 1 Hz timer).
  * Tab-aware UI refresh filtering and reusable `ThreadPoolExecutor` instances.
  * `load_config()` cached by `st_mtime_ns` to avoid reparsing unchanged JSON.
  * Centralized Pomodoro transition notifications in `macos-cc-automator.service` and resilient `udevadm monitor` auto-restart.
* Inspect Waybar JSON output:
  ```bash
  ~/.local/bin/macos-cc-waybar status | jq .
  ```
* Test built-in toast notification:
  ```bash
  python3 ~/.local/share/macos-control-center/notifier.py "Test" "Standalone macOS toast" 3000 ""
  ```
* Passwordless Dell battery switching: run `./install.sh --with-dell-battery` to install `/usr/local/bin/dell-battery-mode` and `/etc/sudoers.d/dell-battery-mode`.
