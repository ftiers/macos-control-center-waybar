#!/usr/bin/env python3
"""Moteur de télémétrie et de contrôle système pour le Centre de Contrôle macOS (Waybar + PyQt6)."""
from __future__ import annotations

import copy
import glob
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

APP_NAME = "Centre de Contrôle nEVOLYS"
APP_ID = "control-center-plugin"
APP_VERSION = "1.8.7.1"
APP_BUILD = "2026.12.31-r46"
APP_DEVELOPER = "Evolys — nevolys.fr — contact@nevolys.fr"
APP_DIR = Path(__file__).resolve().parent

sys.path.insert(0, str(APP_DIR))
import i18n
from telemetry_icons import (  # noqa: F401
    bluetooth_icon_and_color,
    brightness_icon_and_color,
    volume_icon_and_color,
)

CONFIG_DIR = Path.home() / ".config" / "control-center-plugin"
CONFIG_FILE = CONFIG_DIR / "config.json"
WAYBAR_CFG = Path.home() / ".config" / "waybar" / "config.jsonc"
CPU_STATE_FILE = Path(f"/tmp/macos-cc-cpu-{os.getuid()}.stat")
CACHE_FILE = Path(f"/tmp/macos-cc-cache-{os.getuid()}.json")
STATE_SNAPSHOT_FILE = Path(f"/run/user/{os.getuid()}/macos-cc-state.json")
BATTERY_HELPER = "/usr/local/bin/dell-battery-mode"


def _cache_get(key: str, ttl_s: float) -> Any:
    try:
        if not CACHE_FILE.is_file():
            return None
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        entry = data.get(key)
        if isinstance(entry, dict) and (time.time() - float(entry.get("ts", 0))) < ttl_s:
            return entry.get("val")
    except Exception:
        pass
    return None


def _cache_set(key: str, val: Any) -> None:
    try:
        data: dict[str, Any] = {}
        if CACHE_FILE.is_file():
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        data[key] = {"ts": time.time(), "val": val}
        CACHE_FILE.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass


def _cache_clear(*keys: str) -> None:
    try:
        if not keys:
            STATE_SNAPSHOT_FILE.unlink(missing_ok=True)
        elif any(k in ("wifi_summary", "bt_summary", "power_profile") for k in keys):
            STATE_SNAPSHOT_FILE.unlink(missing_ok=True)
        if not CACHE_FILE.is_file():
            return
        if not keys:
            CACHE_FILE.unlink(missing_ok=True)
            return
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        for k in keys:
            data.pop(k, None)
        CACHE_FILE.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass
LID_HELPER = "/usr/local/bin/macos-cc-lid-mode"
WAYBAR_SIGNAL = 12

DEFAULT_CONFIG: dict[str, Any] = {
    "bar_items": {
        "wifi": True,
        "bluetooth": True,
        "brightness": True,
        "volume": True,
        "cpu": True,
        "cpu_temp": True,
        "ram": True,
        "fan": True,
        "power_profile": True,
        "battery": True,
        "cc_icon": True,
    },
    "compact_mode": False,
    "hide_fan_when_zero": True,
    "refresh_interval": 3,
    "scroll_action": "volume",
    "auto_close_on_blur": True,
    "unified_waybar": True,
    "language": "auto",
    "notifications_mode": "auto",
    "update_check_interval": "daily",
    "update_channel": "production",
    "display_tool": "auto",
    "caffeine_duration_min": 0,
    "pomodoro_enabled": False,
    "pomodoro_work_min": 25,
    "pomodoro_break_min": 5,
    "pomodoro_long_break_min": 15,
    "automation": {
        "enabled": True,
        "notify": True,
        "apply_on_startup": False,
        "on_battery": {
            "battery_mode": "travel",
            "power_profile": "power-saver",
            "brightness_change": True,
            "brightness": 25,
            "refresh_rate": "unchanged",
            "sound_action": "unchanged",
            "sound_volume": 50,
            "wifi": "unchanged",
            "bluetooth": "unchanged",
        },
        "on_ac": {
            "battery_mode": "travel",
            "power_profile": "balanced",
            "brightness_change": True,
            "brightness": 100,
            "refresh_rate": "unchanged",
            "sound_action": "unchanged",
            "sound_volume": 50,
            "wifi": "unchanged",
            "bluetooth": "unchanged",
        },
        "on_bt_audio": {
            "enabled": True,
            "default_profile": "hfp",
            "auto_switch_sink": True,
            "auto_switch_source": True,
            "mic_volume_change": True,
            "mic_volume": 100,
            "per_device": {},
        },
    },
}

REPLACED_MODULES = [
    "backlight",
    "pulseaudio",
    "cpu",
    "custom/battery-mode",
    "power-profiles-daemon",
]


_CFG_CACHE_LOCK = threading.Lock()
_CFG_CACHE_MTIME_NS: int | None = None
_CFG_CACHE_DATA: dict[str, Any] | None = None
_SNAPSHOT_EXECUTOR: ThreadPoolExecutor | None = None
_SNAPSHOT_EXECUTOR_LOCK = threading.Lock()


def _get_snapshot_executor() -> ThreadPoolExecutor:
    global _SNAPSHOT_EXECUTOR
    with _SNAPSHOT_EXECUTOR_LOCK:
        if _SNAPSHOT_EXECUTOR is None:
            _SNAPSHOT_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="macos-cc-snap")
        return _SNAPSHOT_EXECUTOR


def load_config() -> dict[str, Any]:
    global _CFG_CACHE_MTIME_NS, _CFG_CACHE_DATA
    try:
        cur_mtime_ns = CONFIG_FILE.stat().st_mtime_ns if CONFIG_FILE.is_file() else -1
    except OSError:
        cur_mtime_ns = -1

    with _CFG_CACHE_LOCK:
        if _CFG_CACHE_DATA is not None and _CFG_CACHE_MTIME_NS == cur_mtime_ns:
            return copy.deepcopy(_CFG_CACHE_DATA)

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    try:
        if cur_mtime_ns != -1:
            user_cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(user_cfg, dict):
                if isinstance(user_cfg.get("bar_items"), dict):
                    cfg["bar_items"].update(user_cfg["bar_items"])
                if isinstance(user_cfg.get("automation"), dict):
                    u_auto = user_cfg["automation"]
                    for k in ("enabled", "notify", "apply_on_startup"):
                        if k in u_auto:
                            cfg["automation"][k] = u_auto[k]
                    for prof in ("on_battery", "on_ac"):
                        if isinstance(u_auto.get(prof), dict):
                            cfg["automation"][prof].update(u_auto[prof])
                    if isinstance(u_auto.get("on_bt_audio"), dict):
                        u_bt = u_auto["on_bt_audio"]
                        for k in ("enabled", "default_profile", "auto_switch_sink", "auto_switch_source", "mic_volume_change", "mic_volume"):
                            if k in u_bt:
                                cfg["automation"]["on_bt_audio"][k] = u_bt[k]
                        if isinstance(u_bt.get("per_device"), dict):
                            cfg["automation"]["on_bt_audio"]["per_device"] = dict(u_bt["per_device"])
                for k, v in user_cfg.items():
                    if k not in ("bar_items", "automation"):
                        cfg[k] = v
    except Exception:
        pass

    with _CFG_CACHE_LOCK:
        _CFG_CACHE_MTIME_NS = cur_mtime_ns
        _CFG_CACHE_DATA = copy.deepcopy(cfg)
    return cfg


def resolve_display_tool(cfg: dict[str, Any] | None = None) -> str | None:
    if cfg is None:
        cfg = load_config()
    pref = str(cfg.get("display_tool", "auto"))
    if pref == "wdisplays":
        order = ("wdisplays", "lxqt-config-monitor")
    elif pref == "lxqt-config-monitor":
        order = ("lxqt-config-monitor", "wdisplays")
    else:
        order = ("wdisplays", "lxqt-config-monitor")
    for tool in order:
        if shutil.which(tool):
            return tool
    return None


def get_active_lang(cfg: dict[str, Any] | None = None) -> str:
    if cfg is None:
        cfg = load_config()
    return i18n.resolve_lang(str(cfg.get("language", "auto")))


def t(key: str, lang: str | None = None, **kwargs: Any) -> str:
    if lang is None:
        lang = get_active_lang()
    return i18n.tr(key, lang=lang, **kwargs)


def save_config(cfg: dict[str, Any]) -> None:
    global _CFG_CACHE_MTIME_NS, _CFG_CACHE_DATA
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with _CFG_CACHE_LOCK:
        _CFG_CACHE_MTIME_NS = None
        _CFG_CACHE_DATA = None


def run_cmd(args: list[str], timeout: float = 2.5, env_extra: dict[str, str] | None = None) -> str:
    try:
        env = None
        if env_extra:
            env = os.environ.copy()
            env.update(env_extra)
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=timeout, env=env)
    except Exception:
        return ""


def read_text(path: str | Path, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except Exception:
        return default


def read_int(path: str | Path, default: int = 0) -> int:
    try:
        return int(read_text(path, str(default)))
    except Exception:
        return default


def refresh_waybar(reload_config: bool = False) -> None:
    if reload_config:
        subprocess.run(["pkill", "-SIGUSR2", "waybar"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return
    # Réveille instantanément le processus stream (0 fork, zéro clignotement dans Waybar).
    # Utilise une regex ancrée sur python3 pour ne jamais signaler un shell parent.
    # Ne PAS envoyer RTMIN+12 à Waybar si stream tourne, car Waybar tue/relance le module (disparition brève).
    r1 = subprocess.run(
        ["pkill", "-SIGUSR1", "-f", "^python3 .*(macos-cc-waybar|waybar_module\\.py) stream$"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if r1.returncode != 0:
        subprocess.run(["pkill", f"-RTMIN+{WAYBAR_SIGNAL}", "waybar"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def has_system_notification_daemon() -> bool:
    """Vérifie si un daemon org.freedesktop.Notifications est actif sur le bus D-Bus."""
    if not shutil.which("notify-send"):
        return False
    out = run_cmd(["busctl", "--user", "list", "--acquired", "--no-legend"], timeout=1.2)
    if "org.freedesktop.Notifications" in out:
        return True
    # Fallback rapide si busctl indisponible
    if not out:
        for proc in ("dunst", "mako", "swaync", "lxqt-notificationd", "xfce4-notifyd", "notification-daemon"):
            if subprocess.run(["pgrep", "-x", proc], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0:
                return True
    return False


def send_notification(
    title: str,
    body: str,
    icon: str = "",
    sync_id: str = "9915",
    timeout_ms: int = 3200,
    cfg: dict[str, Any] | None = None,
) -> None:
    """Envoie une notification (système si disponible, sinon toast macOS intégré)."""
    if cfg is None:
        cfg = load_config()
    mode = str(cfg.get("notifications_mode", "auto"))
    if mode == "off":
        return

    use_builtin = False
    if mode == "builtin":
        use_builtin = True
    elif mode == "system":
        use_builtin = False
    else:
        use_builtin = not has_system_notification_daemon()

    if not use_builtin and shutil.which("notify-send"):
        res = subprocess.run(
            ["notify-send", "-a", t("wb_title", get_active_lang(cfg)), "-r", str(sync_id), "-t", str(timeout_ms), title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2.0,
            check=False,
        )
        if res.returncode == 0:
            return
        if mode == "system":
            return

    # Fallback / mode intégré : toast PyQt6 macOS autonome
    notifier_script = APP_DIR / "notifier.py"
    if notifier_script.is_file():
        subprocess.Popen(
            [sys.executable, str(notifier_script), title, body, str(timeout_ms), icon],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


# ---------------------------------------------------------------------------
# CPU / RAM / THERMIQUE / VENTILATEUR / DISQUE / PROCESSUS
# ---------------------------------------------------------------------------

def get_cpu_stats() -> dict[str, Any]:
    usage = 0.0
    try:
        line = read_text("/proc/stat").splitlines()[0]
        parts = [int(x) for x in line.split()[1:]]
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
        total = sum(parts)
        prev_total = prev_idle = 0
        if CPU_STATE_FILE.is_file():
            raw = CPU_STATE_FILE.read_text(encoding="utf-8").strip().split()
            if len(raw) == 2:
                prev_total, prev_idle = int(raw[0]), int(raw[1])
        CPU_STATE_FILE.write_text(f"{total} {idle}\n", encoding="utf-8")
        dt = total - prev_total
        di = idle - prev_idle
        if dt > 0:
            usage = max(0.0, min(100.0, (dt - di) * 100.0 / dt))
    except Exception:
        pass

    freqs = []
    for p in glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq"):
        val = read_int(p, 0)
        if val > 0:
            freqs.append(val / 1000.0)
    max_mhz = int(round(max(freqs))) if freqs else 0
    avg_mhz = int(round(sum(freqs) / len(freqs))) if freqs else 0

    load_parts = read_text("/proc/loadavg").split()
    load_1m = load_parts[0] if load_parts else "0.00"
    gov = read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "n/a")
    epp = read_text("/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference", "n/a")
    pkg_throttles = read_int("/sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count", 0)
    rapl_pl1_w = read_int("/sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw", 0) / 1_000_000.0

    return {
        "usage": round(usage, 1),
        "usage_int": int(round(usage)),
        "max_mhz": max_mhz,
        "avg_mhz": avg_mhz,
        "load_1m": load_1m,
        "governor": gov,
        "epp": epp,
        "pkg_throttles": pkg_throttles,
        "rapl_pl1_w": round(rapl_pl1_w, 1),
    }


def get_ram_stats() -> dict[str, Any]:
    info: dict[str, int] = {}
    for line in read_text("/proc/meminfo").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            m = re.search(r"(\d+)", v)
            if m:
                info[k.strip()] = int(m.group(1))
    total_kb = info.get("MemTotal", 1)
    avail_kb = info.get("MemAvailable", 0)
    used_kb = max(0, total_kb - avail_kb)
    swap_total_kb = info.get("SwapTotal", 0)
    swap_free_kb = info.get("SwapFree", 0)
    swap_used_kb = max(0, swap_total_kb - swap_free_kb)
    pct = used_kb * 100.0 / total_kb if total_kb > 0 else 0.0
    return {
        "used_gb": round(used_kb / (1024 * 1024), 1),
        "total_gb": round(total_kb / (1024 * 1024), 1),
        "pct": int(round(pct)),
        "swap_used_mb": int(round(swap_used_kb / 1024)),
        "swap_total_gb": round(swap_total_kb / (1024 * 1024), 1),
    }


_HWMON_MAP: dict[str, str] = {}
_BAT_STATIC_CACHE: dict[str, Any] = {}


def _get_hwmon_map() -> dict[str, str]:
    global _HWMON_MAP
    if not _HWMON_MAP:
        mapping: dict[str, str] = {}
        for d in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
            name = read_text(f"{d}/name")
            if name:
                mapping[name] = d
        _HWMON_MAP = mapping
    return _HWMON_MAP


def get_thermal_and_fan(lang: str | None = None) -> dict[str, Any]:
    lang = lang or get_active_lang()
    cpu_temp = 0.0
    nvme_temp = 0.0
    wifi_temp = 0.0
    ram_temp = 0.0
    fan_rpm = 0
    fan_max = 3800
    sensors_list: list[tuple[str, str]] = []

    hw = _get_hwmon_map()
    if "coretemp" in hw:
        t_val = read_int(f"{hw['coretemp']}/temp1_input", 0) / 1000.0
        if t_val > 0:
            cpu_temp = round(t_val, 1)
            sensors_list.append((t("sensor_cpu", lang), f"{cpu_temp:.1f} °C"))
    if "nvme" in hw:
        t_val = read_int(f"{hw['nvme']}/temp1_input", 0) / 1000.0
        if t_val > 0:
            nvme_temp = round(t_val, 1)
            sensors_list.append((t("sensor_nvme", lang), f"{nvme_temp:.1f} °C"))
    if "iwlwifi_1" in hw:
        t_val = read_int(f"{hw['iwlwifi_1']}/temp1_input", 0) / 1000.0
        if t_val > 0:
            wifi_temp = round(t_val, 1)
            sensors_list.append((t("sensor_wifi", lang), f"{wifi_temp:.1f} °C"))
    if "spd5118" in hw:
        t_val = read_int(f"{hw['spd5118']}/temp1_input", 0) / 1000.0
        if t_val > 0:
            ram_temp = round(t_val, 1)
            sensors_list.append((t("sensor_ram", lang), f"{ram_temp:.1f} °C"))
    if "dell_smm" in hw:
        fan_rpm = read_int(f"{hw['dell_smm']}/fan1_input", 0)
        fan_max = read_int(f"{hw['dell_smm']}/fan1_max", 3800) or 3800
        amb = read_int(f"{hw['dell_smm']}/temp2_input", 0) / 1000.0
        if amb > 0:
            sensors_list.append((t("sensor_chassis", lang), f"{amb:.1f} °C"))

    sensors_list.append((t("sensor_fan", lang), f"{fan_rpm} RPM (max {fan_max})"))
    return {
        "cpu_temp": cpu_temp,
        "cpu_temp_int": int(round(cpu_temp)),
        "nvme_temp": nvme_temp,
        "wifi_temp": wifi_temp,
        "ram_temp": ram_temp,
        "fan_rpm": fan_rpm,
        "fan_max": fan_max,
        "sensors_list": sensors_list,
    }


def get_disk_stats() -> dict[str, Any]:
    try:
        du = shutil.disk_usage("/")
        pct = int(round(du.used * 100.0 / du.total))
        return {
            "used_gb": round(du.used / (1024**3), 1),
            "free_gb": round(du.free / (1024**3), 1),
            "total_gb": round(du.total / (1024**3), 1),
            "pct": pct,
        }
    except Exception:
        return {"used_gb": 0.0, "free_gb": 0.0, "total_gb": 0.0, "pct": 0}


def get_top_processes(limit: int = 5) -> dict[str, list[tuple[str, str, str]]]:
    def parse_ps(sort_key: str) -> list[tuple[str, str, str]]:
        out = run_cmd(["ps", "-eo", "comm,%cpu,%mem", f"--sort=-{sort_key}"], timeout=2.0)
        res = []
        for line in out.splitlines()[1 : limit + 1]:
            parts = line.split()
            if len(parts) >= 3:
                res.append((parts[0], f"{parts[1]}%", f"{parts[2]}%"))
        return res

    return {"cpu": parse_ps("%cpu"), "mem": parse_ps("%mem")}


# ---------------------------------------------------------------------------
# BATTERIE & MODES DE CHARGE DELL
# ---------------------------------------------------------------------------

def _format_duration(total_min: int) -> str:
    if total_min <= 0:
        return "< 1 min"
    if total_min < 60:
        return f"{total_min} min"
    return f"{total_min // 60}h {total_min % 60:02d}min"


def _find_battery_path() -> Path | None:
    cands = sorted(Path("/sys/class/power_supply").glob("BAT*"))
    for p in cands:
        if p.is_dir() and ((p / "charge_control_end_threshold").exists() or (p / "charge_control_start_threshold").exists()):
            return p
    for p in cands:
        if p.is_dir():
            return p
    return None


def has_battery_threshold_support() -> bool:
    bat = _find_battery_path()
    if not bat:
        return False
    return (bat / "charge_control_end_threshold").exists() or (bat / "charge_control_start_threshold").exists()


def get_battery_stats(lang: str | None = None) -> dict[str, Any]:
    lang = lang or get_active_lang()
    bat = _find_battery_path()
    if bat is None or not bat.is_dir():
        return {"present": False, "thresholds_supported": False}

    # Métadonnées statiques cachées en mémoire (évite des lectures ACPI/EC lentes à chaque tick)
    if not _BAT_STATIC_CACHE:
        mday = read_text(bat / "manufacture_day", "")
        mmonth = read_text(bat / "manufacture_month", "")
        myear = read_text(bat / "manufacture_year", "")
        _BAT_STATIC_CACHE.update({
            "charge_design": read_int(bat / "charge_full_design", 0),
            "voltage_design": read_int(bat / "voltage_min_design", 15000000) or 15000000,
            "cycles": read_int(bat / "cycle_count", 0),
            "health_txt": read_text(bat / "health", "N/A"),
            "model": read_text(bat / "model_name", "BAT0"),
            "manuf": read_text(bat / "manufacturer", ""),
            "tech": read_text(bat / "technology", ""),
            "manuf_date": f"{int(mday):02d}/{int(mmonth):02d}/{int(myear):04d}" if (mday.isdigit() and mmonth.isdigit() and myear.isdigit()) else "",
            "thresholds_supported": has_battery_threshold_support(),
        })

    charge_design = int(_BAT_STATIC_CACHE["charge_design"])
    voltage_design = int(_BAT_STATIC_CACHE["voltage_design"])
    cycles = int(_BAT_STATIC_CACHE["cycles"])
    health_txt = str(_BAT_STATIC_CACHE["health_txt"])
    model = str(_BAT_STATIC_CACHE["model"])
    manuf = str(_BAT_STATIC_CACHE["manuf"])
    tech = str(_BAT_STATIC_CACHE["tech"])
    manuf_date = str(_BAT_STATIC_CACHE["manuf_date"])

    cap = read_int(bat / "capacity", 0)
    status = read_text(bat / "status", "Unknown")
    ac_online = read_int("/sys/class/power_supply/AC/online", 0) == 1
    start = read_int(bat / "charge_control_start_threshold", 0)
    end = read_int(bat / "charge_control_end_threshold", 100)
    charge_now = read_int(bat / "charge_now", 0)
    charge_full = read_int(bat / "charge_full", 0)
    current_now = abs(read_int(bat / "current_now", 0))
    voltage_now = read_int(bat / "voltage_now", 0)
    temp_raw = read_text(bat / "temp", "")
    temp_c = round(int(temp_raw) / 10.0, 1) if temp_raw.lstrip("-").isdigit() else None

    vnom = voltage_design / 1_000_000.0
    cur_mah = int(round(charge_now / 1000.0))
    full_mah = int(round(charge_full / 1000.0))
    design_mah = int(round(charge_design / 1000.0))
    cur_wh = round((charge_now / 1_000_000.0) * vnom, 1)
    full_wh = round((charge_full / 1_000_000.0) * vnom, 1)
    design_wh = round((charge_design / 1_000_000.0) * vnom, 1)
    volt_v = round(voltage_now / 1_000_000.0, 2)
    amp_a = round(current_now / 1_000_000.0, 2)
    power_w = round(volt_v * amp_a, 1)
    health_pct = round(charge_full * 100.0 / charge_design, 1) if charge_design > 0 else 0.0
    wear_pct = round(max(0.0, 100.0 - health_pct), 1) if charge_design > 0 else 0.0

    if end >= 95:
        mode = "travel"
        mode_label = t("mode_travel", lang, start=start, end=end)
    elif start <= 55 and end <= 85:
        mode = "eco"
        mode_label = t("mode_eco", lang, start=start, end=end)
    elif start >= 70 and end <= 85:
        mode = "normal"
        mode_label = t("mode_normal", lang, start=start, end=end)
    else:
        mode = "normal"
        mode_label = t("mode_custom", lang, start=start, end=end)

    if cap >= 90:
        level_icon = ""
    elif cap >= 65:
        level_icon = ""
    elif cap >= 40:
        level_icon = ""
    elif cap >= 15:
        level_icon = ""
    else:
        level_icon = ""

    time_str = ""
    if status == "Charging":
        state_icon = ""
        status_fr = t("bat_charging", lang)
        power_str = f"+{power_w:.1f} W"
        if current_now > 50000 and charge_full > 0:
            target = charge_full * end // 100
            if target > charge_now:
                mins = (target - charge_now) * 60 // current_now
                time_str = t("time_to_target", lang, dur=_format_duration(mins), end=end)
            else:
                time_str = t("time_imminent", lang, end=end)
    elif status == "Discharging":
        state_icon = ""
        status_fr = t("bat_discharging", lang)
        power_str = f"-{power_w:.1f} W"
        if current_now > 50000:
            mins = charge_now * 60 // current_now
            time_str = t("time_left", lang, dur=_format_duration(mins))
    elif status == "Full":
        state_icon = ""
        status_fr = t("bat_full", lang)
        power_str = "0.0 W"
    else:
        state_icon = ""
        status_fr = t("bat_threshold", lang, start=start, end=end) if ac_online else t("bat_idle", lang)
        power_str = f"{power_w:.1f} W"

    return {
        "present": True,
        "thresholds_supported": has_battery_threshold_support(),
        "capacity": cap,
        "status": status,
        "status_fr": status_fr,
        "ac_online": ac_online,
        "start": start,
        "end": end,
        "mode": mode,
        "mode_label": mode_label,
        "level_icon": level_icon,
        "state_icon": state_icon,
        "power_w": power_w,
        "power_str": power_str,
        "volt_v": volt_v,
        "amp_a": amp_a,
        "cur_mah": cur_mah,
        "full_mah": full_mah,
        "design_mah": design_mah,
        "cur_wh": cur_wh,
        "full_wh": full_wh,
        "design_wh": design_wh,
        "health_pct": health_pct,
        "wear_pct": wear_pct,
        "health_txt": health_txt,
        "cycles": cycles,
        "temp_c": temp_c,
        "model": model,
        "manuf": manuf,
        "tech": tech,
        "manuf_date": manuf_date,
        "time_str": time_str,
    }


def set_battery_mode(mode: str) -> bool:
    if mode not in ("normal", "eco", "travel"):
        return False
    res = subprocess.run(["sudo", "-n", BATTERY_HELPER, mode], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if res.returncode != 0 and shutil.which("pkexec"):
        res = subprocess.run(["pkexec", BATTERY_HELPER, mode], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if res.returncode == 0:
        refresh_waybar()
        return True
    return False


# ---------------------------------------------------------------------------
# PROFIL ÉNERGIE CPU (power-profiles-daemon)
# ---------------------------------------------------------------------------

def get_power_profile() -> str:
    cached = _cache_get("power_profile", 60.0)
    if isinstance(cached, str):
        return cached
    val = ""
    # Appel D-Bus direct via busctl (~7 ms au lieu de ~194 ms avec powerprofilesctl)
    if shutil.which("busctl"):
        for svc, path in (
            ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
            ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
        ):
            out = run_cmd(["busctl", "--system", "get-property", svc, path, svc, "ActiveProfile"], timeout=0.8).strip()
            m = re.search(r'"([^"]+)"', out)
            if m and m.group(1) in ("power-saver", "balanced", "performance"):
                val = m.group(1)
                break
    if not val:
        p = run_cmd(["powerprofilesctl", "get"], timeout=1.5).strip()
        val = p if p in ("power-saver", "balanced", "performance") else "balanced"
    _cache_set("power_profile", val)
    return val


def set_power_profile(profile: str) -> bool:
    if profile not in ("power-saver", "balanced", "performance"):
        return False
    ok = False
    # Appel D-Bus direct via busctl (~7 ms au lieu de ~200 ms avec powerprofilesctl)
    if shutil.which("busctl"):
        for svc, path in (
            ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
            ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
        ):
            res = subprocess.run(
                ["busctl", "--system", "set-property", svc, path, svc, "ActiveProfile", "s", profile],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
                check=False,
            )
            if res.returncode == 0:
                ok = True
                break
    if not ok:
        res = subprocess.run(
            ["powerprofilesctl", "set", profile],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2.0,
            check=False,
        )
        ok = res.returncode == 0
    if ok:
        _cache_set("power_profile", profile)
        _patch_snapshot("power_profile", profile)
        refresh_waybar()
        return True
    return False


# ---------------------------------------------------------------------------
# LUMINOSITÉ & ÉCRAN (busctl systemd-logind + wlr-randr)
# ---------------------------------------------------------------------------

def _backlight_dev() -> tuple[str, Path] | tuple[None, None]:
    for d in sorted(glob.glob("/sys/class/backlight/*")):
        p = Path(d)
        if p.is_dir():
            return p.name, p
    return None, None


def get_brightness() -> dict[str, Any]:
    dev, p = _backlight_dev()
    if not dev or not p:
        return {"available": False, "pct": 0, "dev": ""}
    cur = read_int(p / "brightness", 0)
    mx = read_int(p / "max_brightness", 100) or 100
    pct = max(0, min(100, int(round(cur * 100.0 / mx))))
    return {"available": True, "pct": pct, "dev": dev, "cur": cur, "max": mx}


def set_brightness_pct(pct: int) -> bool:
    dev, p = _backlight_dev()
    if not dev or not p:
        return False
    pct = max(5, min(100, int(pct)))
    mx = read_int(p / "max_brightness", 100) or 100
    val = max(1, min(mx, int(round(pct * mx / 100.0))))
    res = subprocess.run(
        [
            "busctl",
            "call",
            "org.freedesktop.login1",
            "/org/freedesktop/login1/session/auto",
            "org.freedesktop.login1.Session",
            "SetBrightness",
            "ssu",
            "backlight",
            dev,
            str(val),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if res.returncode == 0:
        refresh_waybar()
        return True
    return False


def _parse_xrandr_outputs(out: str, lang: str) -> dict[str, Any]:
    """Parse la sortie de `xrandr --query` au même format que wlr-randr."""
    outputs: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    edp_hz = ""

    for line in out.splitlines():
        m_conn = re.match(r"^(\S+)\s+connected\b(.*)$", line)
        if m_conn:
            name = m_conn.group(1)
            rest = m_conn.group(2)
            label = f"{name} ({t('disp_internal', lang)})" if name.startswith("eDP") else name
            cur = {
                "name": name,
                "label": label,
                "enabled": bool(re.search(r"\b\d+x\d+\+\d+\+\d+\b", rest)),
                "mode": "",
                "current_spec": "",
                "modes": [],
                "_seen": set(),
            }
            outputs.append(cur)
            continue
        if line and not line[0].isspace():
            cur = None
            continue
        if cur is not None:
            m_res = re.match(r"^\s+(\d+x\d+)\s+(.*)$", line)
            if not m_res:
                continue
            res = m_res.group(1)
            for token in m_res.group(2).split():
                m_hz = re.match(r"^([0-9.]+)(\*?)\+?$", token)
                if not m_hz:
                    continue
                hz_exact = m_hz.group(1)
                hz_f = float(hz_exact)
                is_cur = "*" in token
                is_pref = "+" in token
                spec = f"{res}@{hz_exact}Hz"
                hz_disp = f"{hz_f:.0f}" if abs(hz_f - round(hz_f)) < 0.04 else f"{hz_f:.2f}"
                star = " ★" if is_pref else ""
                lbl = f"{res.replace('x', '×')} @ {hz_disp} Hz{star}"
                dedup_key = (res, round(hz_f, 1))
                mode_entry = {
                    "res": res,
                    "hz": hz_f,
                    "hz_exact": hz_exact,
                    "spec": spec,
                    "label": lbl,
                    "current": is_cur,
                    "preferred": is_pref,
                }
                if dedup_key not in cur["_seen"]:
                    cur["_seen"].add(dedup_key)
                    cur["modes"].append(mode_entry)
                elif is_cur:
                    for i, existing in enumerate(cur["modes"]):
                        if (existing["res"], round(existing["hz"], 1)) == dedup_key:
                            cur["modes"][i] = mode_entry
                            break
                if is_cur:
                    cur["mode"] = f"{res} @ {hz_disp} Hz"
                    cur["current_spec"] = spec
                    if cur["name"].startswith("eDP"):
                        edp_hz = f"{hz_f:.0f}"

    for o in outputs:
        o.pop("_seen", None)
    return {"outputs": outputs, "edp_hz": edp_hz}


def _parse_kscreen_outputs(raw: str, lang: str) -> dict[str, Any]:
    """Parse la sortie JSON de `kscreen-doctor -j` au même format que wlr-randr."""
    outputs: list[dict[str, Any]] = []
    edp_hz = ""
    if not raw.strip():
        return {"outputs": outputs, "edp_hz": edp_hz}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"outputs": outputs, "edp_hz": edp_hz}

    for item in data.get("outputs", []):
        if not isinstance(item, dict) or not item.get("connected", False):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        label = f"{name} ({t('disp_internal', lang)})" if name.startswith("eDP") else name
        cur_mode_id = str(item.get("currentModeId", ""))
        pref_ids = {str(x) for x in item.get("preferredModes", [])}
        cur: dict[str, Any] = {
            "name": name,
            "label": label,
            "enabled": bool(item.get("enabled", True)),
            "mode": "",
            "current_spec": "",
            "modes": [],
            "_seen": set(),
        }
        for m in item.get("modes", []):
            if not isinstance(m, dict):
                continue
            sz = m.get("size") or {}
            w, h = sz.get("width"), sz.get("height")
            hz_raw = m.get("refreshRate")
            if not (w and h and hz_raw):
                continue
            res = f"{int(w)}x{int(h)}"
            hz_f = float(hz_raw)
            hz_exact = f"{hz_f:.6f}"
            mid = str(m.get("id", ""))
            is_cur = mid == cur_mode_id
            is_pref = mid in pref_ids
            spec = f"{res}@{hz_exact}Hz"
            hz_disp = f"{hz_f:.0f}" if abs(hz_f - round(hz_f)) < 0.04 else f"{hz_f:.2f}"
            star = " ★" if is_pref else ""
            lbl = f"{res.replace('x', '×')} @ {hz_disp} Hz{star}"
            dedup_key = (res, round(hz_f, 1))
            mode_entry = {
                "res": res,
                "hz": hz_f,
                "hz_exact": hz_exact,
                "spec": spec,
                "label": lbl,
                "current": is_cur,
                "preferred": is_pref,
            }
            if dedup_key not in cur["_seen"]:
                cur["_seen"].add(dedup_key)
                cur["modes"].append(mode_entry)
            elif is_cur:
                for i, existing in enumerate(cur["modes"]):
                    if (existing["res"], round(existing["hz"], 1)) == dedup_key:
                        cur["modes"][i] = mode_entry
                        break
            if is_cur:
                cur["mode"] = f"{res} @ {hz_disp} Hz"
                cur["current_spec"] = spec
                if cur["name"].startswith("eDP"):
                    edp_hz = f"{hz_f:.0f}"
        cur.pop("_seen", None)
        outputs.append(cur)
    return {"outputs": outputs, "edp_hz": edp_hz}


def get_display_info(lang: str | None = None) -> dict[str, Any]:
    lang = lang or get_active_lang()
    out = run_cmd(["wlr-randr"], timeout=2.0) if shutil.which("wlr-randr") else ""
    outputs: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    in_modes = False
    edp_hz = ""

    for line in out.splitlines():
        if line and not line.startswith(" "):
            name = line.split()[0]
            model_m = re.search(r'"([^"]+)"', line)
            raw_desc = model_m.group(1) if model_m else ""
            if name.startswith("eDP"):
                label = f"{name} ({t('disp_internal', lang)})"
            else:
                # Extrait un nom lisible (ex. DELL P2219H)
                short = raw_desc.replace(f"({name})", "").strip()
                parts = short.split()
                short_name = " ".join(parts[-3:-1]) if len(parts) >= 3 else (short[:18] or name)
                label = f"{name} ({short_name})" if short_name and short_name != name else name
            cur = {
                "name": name,
                "label": label,
                "enabled": True,
                "mode": "",
                "current_spec": "",
                "modes": [],
                "_seen": set(),
            }
            outputs.append(cur)
            in_modes = False
        elif cur is not None:
            stripped = line.strip()
            if stripped.startswith("Enabled:"):
                cur["enabled"] = "yes" in stripped.lower()
                in_modes = False
            elif stripped == "Modes:":
                in_modes = True
            elif stripped and not line.startswith("    "):
                in_modes = False
            elif in_modes:
                m = re.search(r"(\d+x\d+)\s+px,\s+([0-9.]+)\s+Hz", stripped)
                if m:
                    res = m.group(1)
                    hz_exact = m.group(2)
                    hz_f = float(hz_exact)
                    is_cur = "current" in stripped
                    is_pref = "preferred" in stripped
                    spec = f"{res}@{hz_exact}Hz"
                    hz_disp = f"{hz_f:.0f}" if abs(hz_f - round(hz_f)) < 0.04 else f"{hz_f:.2f}"
                    star = " ★" if is_pref else ""
                    lbl = f"{res.replace('x', '×')} @ {hz_disp} Hz{star}"
                    dedup_key = (res, round(hz_f, 1))

                    mode_entry = {
                        "res": res,
                        "hz": hz_f,
                        "hz_exact": hz_exact,
                        "spec": spec,
                        "label": lbl,
                        "current": is_cur,
                        "preferred": is_pref,
                    }
                    if dedup_key not in cur["_seen"]:
                        cur["_seen"].add(dedup_key)
                        cur["modes"].append(mode_entry)
                    elif is_cur:
                        # Remplace le doublon non actif par le mode actif
                        for i, existing in enumerate(cur["modes"]):
                            if (existing["res"], round(existing["hz"], 1)) == dedup_key:
                                cur["modes"][i] = mode_entry
                                break

                    if is_cur:
                        cur["mode"] = f"{res} @ {hz_disp} Hz"
                        cur["current_spec"] = spec
                        if cur["name"] == "eDP-1":
                            edp_hz = f"{hz_f:.0f}"

    for o in outputs:
        o.pop("_seen", None)
    if outputs:
        return {"outputs": outputs, "edp_hz": edp_hz}

    # Repli X11 (XFCE, MATE, Cinnamon, i3, Openbox, LXQt X11)
    if shutil.which("xrandr") and os.environ.get("DISPLAY"):
        xr_out = run_cmd(["xrandr", "--query"], timeout=2.0, env_extra={"LC_ALL": "C"})
        parsed = _parse_xrandr_outputs(xr_out, lang)
        if parsed["outputs"]:
            return parsed

    # Repli KDE Plasma Wayland
    if shutil.which("kscreen-doctor"):
        ks_out = run_cmd(["kscreen-doctor", "-j"], timeout=2.5)
        parsed = _parse_kscreen_outputs(ks_out, lang)
        if parsed["outputs"]:
            return parsed

    return {"outputs": [], "edp_hz": ""}


def set_display_mode(output_name: str, mode_spec: str, notify: bool = True) -> bool:
    if not output_name or not mode_spec:
        return False

    applied = False
    if shutil.which("wlr-randr"):
        res = subprocess.run(
            ["wlr-randr", "--output", output_name, "--mode", mode_spec],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        applied = res.returncode == 0

    m = re.match(r"^(\d+x\d+)@([0-9.]+)Hz?$", mode_spec)
    if not applied and m and shutil.which("xrandr") and os.environ.get("DISPLAY"):
        res = subprocess.run(
            ["xrandr", "--output", output_name, "--mode", m.group(1), "--rate", m.group(2)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        applied = res.returncode == 0

    if not applied and m and shutil.which("kscreen-doctor"):
        hz_int = round(float(m.group(2)))
        res = subprocess.run(
            ["kscreen-doctor", f"output.{output_name}.mode.{m.group(1)}@{hz_int}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        applied = res.returncode == 0

    if applied:
        if notify:
            cfg = load_config()
            lang = get_active_lang(cfg)
            pretty = mode_spec.replace("x", "×").replace("@", " @ ").replace("Hz", " Hz")
            send_notification(t("notif_disp", lang), f"{output_name} → {pretty}", icon="", sync_id="9916", cfg=cfg)
        return True
    return False


def set_edp_refresh_rate(hz_mode: str) -> bool:
    rate = "60.026001Hz" if hz_mode == "60" else "48.021000Hz"
    return set_display_mode("eDP-1", f"1920x1200@{rate}", notify=False)


# ---------------------------------------------------------------------------
# SON / VOLUME / MICRO / SORTIES AUDIO & PROFILS BLUETOOTH (wpctl + pactl)
# ---------------------------------------------------------------------------

def _pactl_json(kind: str, timeout: float = 2.0) -> list[dict[str, Any]]:
    raw = run_cmd(["pactl", "-f", "json", "list", kind], timeout=timeout, env_extra={"LC_ALL": "C"})
    if not raw.strip():
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _friendly_node_desc(node: dict[str, Any], fallback: str) -> str:
    props = node.get("properties") or {}
    name = str(node.get("name", ""))
    desc = ""
    for cand in (
        props.get("node.description"),
        node.get("description"),
        props.get("device.description"),
        props.get("device.product.name"),
    ):
        if cand and str(cand).strip() not in ("", "(null)", "null"):
            desc = str(cand).strip()
            break
    if not desc:
        desc = fallback
    if name.startswith("bluez_"):
        return f"BT • {desc}"
    if "pci-" in name and "hdmi" not in name.lower():
        return f"PC • {desc}"
    return desc


def get_bt_audio_cards() -> list[dict[str, Any]]:
    cards_out: list[dict[str, Any]] = []
    for c in _pactl_json("cards"):
        cname = str(c.get("name", ""))
        if not cname.startswith("bluez_card."):
            continue
        props = c.get("properties") or {}
        desc = (
            props.get("device.description")
            or props.get("device.alias")
            or props.get("device.product.name")
            or cname
        )
        mac = str(props.get("device.string", "")).upper()
        if not mac:
            m = re.search(r"bluez_card\.([0-9A-Fa-f_]{17})", cname)
            if m:
                mac = m.group(1).replace("_", ":").upper()

        active = str(c.get("active_profile", ""))
        profiles_dict = c.get("profiles") or {}
        avail_keys = [k for k, v in profiles_dict.items() if isinstance(v, dict) and v.get("available", True) and k != "off"]

        a2dp_pref = ["a2dp-sink-ldac", "a2dp-sink-aptx_hd", "a2dp-sink-aptx", "a2dp-sink-aac", "a2dp-sink-sbc_xq", "a2dp-sink-sbc", "a2dp-sink"]
        hfp_pref = ["headset-head-unit-msbc", "headset-head-unit", "headset-head-unit-cvsd"]

        best_a2dp = next((p for p in a2dp_pref if p in avail_keys), None)
        if not best_a2dp:
            best_a2dp = next((k for k in avail_keys if "a2dp" in k), None)

        best_hfp = next((p for p in hfp_pref if p in avail_keys), None)
        if not best_hfp:
            best_hfp = next((k for k in avail_keys if "headset" in k or "hfp" in k or "hsp" in k), None)

        if "a2dp" in active:
            mode = "a2dp"
        elif any(k in active for k in ("headset", "hfp", "hsp")):
            mode = "hfp"
        elif active == "off":
            mode = "off"
        else:
            mode = "other"

        cards_out.append({
            "name": cname,
            "mac": mac,
            "desc": str(desc),
            "active_profile": active,
            "mode": mode,
            "best_a2dp": best_a2dp,
            "best_hfp": best_hfp,
            "profiles": avail_keys,
        })
    return cards_out


def get_audio_stats(include_sinks: bool = False, include_sources: bool = False, include_bt_cards: bool = False) -> dict[str, Any]:
    out = run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=1.5).strip()
    muted = "[MUTED]" in out
    m = re.search(r"Volume:\s*([0-9.]+)", out)
    vol = int(round(float(m.group(1)) * 100)) if m else 0

    mic_out = run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"], timeout=1.5).strip()
    mic_muted = "[MUTED]" in mic_out
    m_mic = re.search(r"Volume:\s*([0-9.]+)", mic_out)
    mic_vol = int(round(float(m_mic.group(1)) * 100)) if m_mic else 100

    default_sink = ""
    sinks: list[dict[str, Any]] = []
    if include_sinks:
        default_sink = run_cmd(["pactl", "get-default-sink"], timeout=1.5).strip()
        for s in _pactl_json("sinks"):
            sname = str(s.get("name", ""))
            sinks.append({
                "name": sname,
                "desc": _friendly_node_desc(s, "Sortie audio"),
                "active": sname == default_sink,
                "is_bt": sname.startswith("bluez_"),
            })

    default_source = ""
    sources: list[dict[str, Any]] = []
    if include_sources:
        default_source = run_cmd(["pactl", "get-default-source"], timeout=1.5).strip()
        for src in _pactl_json("sources"):
            sname = str(src.get("name", ""))
            if sname.endswith(".monitor"):
                continue
            sources.append({
                "name": sname,
                "desc": _friendly_node_desc(src, "Micro"),
                "active": sname == default_source,
                "is_bt": sname.startswith("bluez_"),
            })

    bt_cards = get_bt_audio_cards() if include_bt_cards else []

    return {
        "volume": vol,
        "muted": muted,
        "mic_volume": mic_vol,
        "mic_muted": mic_muted,
        "default_sink": default_sink,
        "sinks": sinks,
        "default_source": default_source,
        "sources": sources,
        "bt_cards": bt_cards,
    }


def _patch_snapshot(section: str, updates: dict[str, Any] | str) -> None:
    """Met à jour instantanément une section du snapshot (0,2 ms) pour Waybar sans attendre 2,5 s."""
    try:
        if not STATE_SNAPSHOT_FILE.is_file():
            return
        data = json.loads(STATE_SNAPSHOT_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return
        if isinstance(updates, dict) and isinstance(data.get(section), dict):
            data[section].update(updates)
        else:
            data[section] = updates
        data["ts"] = time.time()
        tmp = STATE_SNAPSHOT_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_SNAPSHOT_FILE)
    except Exception:
        pass


def set_volume_pct(pct: int) -> None:
    pct = max(0, min(120, int(pct)))
    subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{pct}%"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    _patch_snapshot("audio", {"volume": pct})
    refresh_waybar()


def set_mic_volume_pct(pct: int) -> None:
    pct = max(0, min(150, int(pct)))
    subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SOURCE@", f"{pct}%"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    _patch_snapshot("audio", {"mic_volume": pct})
    refresh_waybar()


def adjust_volume(delta_pct: int) -> None:
    sign = "+" if delta_pct >= 0 else "-"
    subprocess.run(["wpctl", "set-volume", "-l", "1.2", "@DEFAULT_AUDIO_SINK@", f"{abs(delta_pct)}%{sign}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    out = run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=1.0).strip()
    m = re.search(r"Volume:\s*([0-9.]+)", out)
    if m:
        _patch_snapshot("audio", {"volume": int(round(float(m.group(1)) * 100)), "muted": "[MUTED]" in out})
    refresh_waybar()


def toggle_mute() -> None:
    subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    out = run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=1.0).strip()
    _patch_snapshot("audio", {"muted": "[MUTED]" in out})
    refresh_waybar()


def toggle_mic_mute() -> None:
    subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    out = run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"], timeout=1.0).strip()
    _patch_snapshot("audio", {"mic_muted": "[MUTED]" in out})
    refresh_waybar()


def set_default_sink(sink_name: str) -> None:
    subprocess.run(["pactl", "set-default-sink", sink_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    inputs_out = run_cmd(["pactl", "list", "short", "sink-inputs"], timeout=1.5)
    for line in inputs_out.splitlines():
        parts = line.split()
        if parts and parts[0].isdigit():
            subprocess.run(["pactl", "move-sink-input", parts[0], sink_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    refresh_waybar()


def set_default_source(source_name: str) -> None:
    subprocess.run(["pactl", "set-default-source", source_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    outputs_out = run_cmd(["pactl", "list", "short", "source-outputs"], timeout=1.5)
    for line in outputs_out.splitlines():
        parts = line.split()
        if parts and parts[0].isdigit():
            subprocess.run(["pactl", "move-source-output", parts[0], source_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    refresh_waybar()


def set_bt_card_profile(
    card_name: str,
    mode_or_profile: str,
    switch_sink: bool = True,
    switch_source: bool = True,
) -> tuple[bool, str]:
    """Change le profil d'une carte Bluetooth ('a2dp', 'hfp', ou nom exact) et bascule son/micro."""
    cards = get_bt_audio_cards()
    card = next((c for c in cards if c["name"] == card_name), None)
    if not card:
        return False, "Carte Bluetooth introuvable"

    target_profile = mode_or_profile
    if mode_or_profile == "a2dp":
        target_profile = card.get("best_a2dp") or ""
    elif mode_or_profile == "hfp":
        target_profile = card.get("best_hfp") or ""

    if not target_profile:
        return False, f"Profil {mode_or_profile} indisponible sur {card['desc']}"

    res = subprocess.run(
        ["pactl", "set-card-profile", card_name, target_profile],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if res.returncode != 0:
        return False, "Échec set-card-profile"

    # Laisse PipeWire/WirePlumber créer le sink/source BlueZ
    time.sleep(0.55)
    mac_us = card["mac"].replace(":", "_") if card["mac"] else ""

    if switch_sink:
        sinks = _pactl_json("sinks")
        bt_sink = next((s["name"] for s in sinks if s.get("name", "").startswith("bluez_") and (not mac_us or mac_us in s.get("name", ""))), None)
        if bt_sink:
            set_default_sink(bt_sink)

    if switch_source:
        sources = [s for s in _pactl_json("sources") if not str(s.get("name", "")).endswith(".monitor")]
        is_hfp = any(k in target_profile for k in ("headset", "hfp", "hsp"))
        if is_hfp:
            bt_src = next((s["name"] for s in sources if s.get("name", "").startswith("bluez_") and (not mac_us or mac_us in s.get("name", ""))), None)
            if bt_src:
                set_default_source(bt_src)
        else:
            # En mode Hi-Fi A2DP, repasse le micro sur le micro interne PC
            pc_src = next((s["name"] for s in sources if not s.get("name", "").startswith("bluez_")), None)
            if pc_src:
                set_default_source(pc_src)

    refresh_waybar()
    return True, target_profile


def apply_bt_audio_automation(card_name: str | None = None, cfg: dict[str, Any] | None = None, notify: bool | None = None) -> list[str]:
    """Applique la règle d'automatisation son/micro pour les casques Bluetooth connectés."""
    if cfg is None:
        cfg = load_config()
    auto = cfg.get("automation", {})
    bt_cfg = auto.get("on_bt_audio", {})
    if not bt_cfg.get("enabled", True):
        return []

    cards = get_bt_audio_cards()
    if card_name:
        cards = [c for c in cards if c["name"] == card_name]
    if not cards:
        return []

    per_dev = bt_cfg.get("per_device", {}) or {}
    default_prof = bt_cfg.get("default_profile", "hfp")
    sw_sink = bool(bt_cfg.get("auto_switch_sink", True))
    sw_src = bool(bt_cfg.get("auto_switch_source", True))
    mic_vol_chg = bool(bt_cfg.get("mic_volume_change", True))
    mic_vol_val = max(0, min(150, int(bt_cfg.get("mic_volume", 100))))
    applied: list[str] = []

    for c in cards:
        dev_rule = per_dev.get(c["mac"]) or per_dev.get(c["desc"]) or "default"
        target = default_prof if dev_rule == "default" else dev_rule
        if target in ("a2dp", "hfp"):
            ok, _prof = set_bt_card_profile(c["name"], target, switch_sink=sw_sink, switch_source=sw_src)
            if ok:
                if mic_vol_chg:
                    set_mic_volume_pct(mic_vol_val)
                lbl = "Son + Micro BT (HFP)" if target == "hfp" else "Musique Hi-Fi (A2DP)"
                applied.append(f"{c['desc']} → {lbl}" + (f" (Micro {mic_vol_val}%)" if mic_vol_chg else ""))
        elif target == "unchanged" and (sw_sink or sw_src):
            mac_us = c["mac"].replace(":", "_") if c["mac"] else ""
            if sw_sink:
                bt_sink = next((s["name"] for s in _pactl_json("sinks") if s.get("name", "").startswith("bluez_") and (not mac_us or mac_us in s.get("name", ""))), None)
                if bt_sink:
                    set_default_sink(bt_sink)
                    applied.append(f"Sortie → {c['desc']}")
            if sw_src:
                bt_src = next((s["name"] for s in _pactl_json("sources") if not str(s.get("name", "")).endswith(".monitor") and s.get("name", "").startswith("bluez_") and (not mac_us or mac_us in s.get("name", ""))), None)
                if bt_src:
                    set_default_source(bt_src)
                    if mic_vol_chg:
                        set_mic_volume_pct(mic_vol_val)
                    applied.append(f"Micro → {c['desc']}" + (f" ({mic_vol_val}%)" if mic_vol_chg else ""))

    lang = get_active_lang(cfg)
    should_notify = auto.get("notify", True) if notify is None else notify
    if should_notify and applied:
        send_notification(t("notif_bt_audio", lang), " • ".join(applied), icon="", sync_id="9914", cfg=cfg)
    return applied


# ---------------------------------------------------------------------------
# WI-FI (nmcli)
# ---------------------------------------------------------------------------

def get_saved_wifi_ssids() -> set[str]:
    out = run_cmd(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], timeout=1.5)
    saved: set[str] = set()
    for line in out.splitlines():
        parts = line.split(":")
        if len(parts) >= 2 and "wireless" in parts[1].lower():
            saved.add(parts[0].strip())
    return saved


def get_wifi_stats(include_networks: bool = False, rescan: bool = False) -> dict[str, Any]:
    if not include_networks and not rescan:
        cached = _cache_get("wifi_summary", 30.0)
        if isinstance(cached, dict):
            return cached
    radio = run_cmd(["nmcli", "radio", "wifi"], timeout=1.5).strip().lower()
    enabled = radio == "enabled"
    ssid = ""
    signal = 0
    networks: list[dict[str, Any]] = []

    if enabled:
        saved = get_saved_wifi_ssids() if include_networks else set()
        args = ["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list"]
        if not rescan:
            args += ["--rescan", "no"]
        out = run_cmd(args, timeout=4.0 if rescan else 2.0)
        seen: set[str] = set()
        for line in out.splitlines():
            parts = line.split(":")
            if len(parts) < 4:
                continue
            active = parts[0] in ("yes", "oui")
            net_ssid = parts[1].strip()
            sig = int(parts[2]) if parts[2].isdigit() else 0
            sec = parts[3].strip()
            if not net_ssid:
                continue
            if active:
                ssid = net_ssid
                signal = sig
            if include_networks and net_ssid not in seen:
                seen.add(net_ssid)
                networks.append({
                    "ssid": net_ssid,
                    "signal": sig,
                    "active": active,
                    "security": sec,
                    "saved": net_ssid in saved,
                    "secured": bool(sec) and sec != "--",
                })
        networks.sort(key=lambda x: (not x["active"], -x["signal"]))

    res = {
        "enabled": enabled,
        "connected": bool(ssid),
        "ssid": ssid,
        "signal": signal,
        "networks": networks,
    }
    if not include_networks and not rescan:
        _cache_set("wifi_summary", res)
    return res


def set_wifi_enabled(enable: bool) -> None:
    subprocess.run(["nmcli", "radio", "wifi", "on" if enable else "off"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    _cache_clear("wifi_summary")
    refresh_waybar()


def connect_wifi_ssid(ssid: str, password: str | None = None) -> tuple[bool, str]:
    cmd = ["nmcli", "dev", "wifi", "connect", ssid]
    if password:
        cmd += ["password", password]
    res = subprocess.run(cmd, text=True, capture_output=True, timeout=15, check=False)
    refresh_waybar()
    return (res.returncode == 0, (res.stdout + res.stderr).strip())


def disconnect_wifi() -> bool:
    dev = ""
    out = run_cmd(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "dev", "status"], timeout=1.5)
    for line in out.splitlines():
        parts = line.split(":")
        if len(parts) >= 3 and parts[1] == "wifi" and parts[2] == "connected":
            dev = parts[0]
            break
    if not dev:
        return False
    res = subprocess.run(["nmcli", "dev", "disconnect", dev], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    refresh_waybar()
    return res.returncode == 0


def forget_wifi_ssid(ssid: str) -> bool:
    res = subprocess.run(["nmcli", "connection", "delete", ssid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    refresh_waybar()
    return res.returncode == 0


# ---------------------------------------------------------------------------
# BLUETOOTH (bluetoothctl)
# ---------------------------------------------------------------------------

def get_bt_device_battery(mac: str) -> int | None:
    info = run_cmd(["bluetoothctl", "info", mac], timeout=1.2)
    m = re.search(r"Battery Percentage:.*\((\d+)\)", info)
    return int(m.group(1)) if m else None


def get_bluetooth_stats(include_devices: bool = False) -> dict[str, Any]:
    if not include_devices:
        cached = _cache_get("bt_summary", 30.0)
        if isinstance(cached, dict):
            return cached
    show = run_cmd(["bluetoothctl", "show"], timeout=1.5)
    powered = "Powered: yes" in show
    connected_devices: list[dict[str, Any]] = []
    paired_devices: list[dict[str, Any]] = []

    if powered:
        conn_out = run_cmd(["bluetoothctl", "devices", "Connected"], timeout=1.5)
        conn_macs: set[str] = set()
        bat_cache: dict[str, int | None] = {}
        for line in conn_out.splitlines():
            m = re.match(r"Device\s+([0-9A-F:]+)\s+(.+)", line.strip())
            if m:
                mac, name = m.group(1), m.group(2)
                conn_macs.add(mac)
                bat = get_bt_device_battery(mac)
                bat_cache[mac] = bat
                connected_devices.append({"mac": mac, "name": name, "battery": bat})

        if include_devices:
            paired_out = run_cmd(["bluetoothctl", "devices", "Paired"], timeout=1.5)
            seen_macs: set[str] = set()
            for line in paired_out.splitlines():
                m = re.match(r"Device\s+([0-9A-F:]+)\s+(.+)", line.strip())
                if m and m.group(1) not in seen_macs:
                    mac, name = m.group(1), m.group(2)
                    seen_macs.add(mac)
                    is_conn = mac in conn_macs
                    paired_devices.append({
                        "mac": mac,
                        "name": name,
                        "connected": is_conn,
                        "battery": bat_cache.get(mac) if is_conn else None,
                    })
            paired_devices.sort(key=lambda d: (not d["connected"], d["name"].lower()))

    res = {
        "powered": powered,
        "connected": len(connected_devices) > 0,
        "connected_names": [d["name"] for d in connected_devices],
        "connected_devices": connected_devices,
        "devices": paired_devices,
    }
    if not include_devices:
        _cache_set("bt_summary", res)
    return res


def set_bluetooth_powered(enable: bool) -> None:
    subprocess.run(["bluetoothctl", "power", "on" if enable else "off"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    _cache_clear("bt_summary")
    refresh_waybar()


def toggle_bluetooth_device(mac: str, currently_connected: bool) -> bool:
    action = "disconnect" if currently_connected else "connect"
    res = subprocess.run(["bluetoothctl", action, mac], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
    _cache_clear("bt_summary")
    refresh_waybar()
    return res.returncode == 0


def scan_new_bt_devices(timeout_s: int = 5) -> list[dict[str, str]]:
    """Scanne les nouveaux appareils Bluetooth non appairés pendant timeout_s secondes."""
    if not shutil.which("bluetoothctl"):
        return []
    paired_out = run_cmd(["bluetoothctl", "devices", "Paired"], timeout=2.0)
    paired_macs: set[str] = set()
    for line in paired_out.splitlines():
        m = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+", line.strip())
        if m:
            paired_macs.add(m.group(1).upper())

    # Lance un scan borné (timeout géré par bluetoothctl)
    run_cmd(["bluetoothctl", "--timeout", str(max(2, int(timeout_s))), "scan", "on"], timeout=timeout_s + 4)

    all_out = run_cmd(["bluetoothctl", "devices"], timeout=2.0)
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in all_out.splitlines():
        m = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+(.+)", line.strip())
        if not m:
            continue
        mac, name = m.group(1).upper(), m.group(2).strip()
        if mac in paired_macs or mac in seen:
            continue
        # Ignore les adresses MAC brutes sans nom lisible (ex. "AA-BB-CC-DD-EE-FF")
        if re.fullmatch(r"[0-9A-Fa-f]{2}([-:][0-9A-Fa-f]{2}){5}", name):
            continue
        seen.add(mac)
        found.append({"mac": mac, "name": name})
    found.sort(key=lambda d: d["name"].lower())
    return found[:12]


def pair_and_connect_bt_device(mac: str) -> tuple[bool, str]:
    """Appaire, approuve (trust) et connecte un nouvel appareil Bluetooth."""
    if not shutil.which("bluetoothctl"):
        return False, "bluetoothctl missing"
    p = subprocess.run(["bluetoothctl", "pair", mac], text=True, capture_output=True, timeout=18, check=False)
    subprocess.run(["bluetoothctl", "trust", mac], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6, check=False)
    c = subprocess.run(["bluetoothctl", "connect", mac], text=True, capture_output=True, timeout=15, check=False)
    _cache_clear("bt_summary")
    refresh_waybar()
    ok = (p.returncode == 0 or "already exists" in (p.stdout + p.stderr).lower()) and c.returncode == 0
    return ok, (c.stderr or c.stdout or p.stderr or p.stdout).strip()


def remove_bt_device(mac: str) -> bool:
    """Supprime (oublie) un appareil Bluetooth appairé."""
    res = subprocess.run(["bluetoothctl", "remove", mac], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6, check=False)
    _cache_clear("bt_summary")
    refresh_waybar()
    return res.returncode == 0


def get_paired_bt_audio_devices() -> list[dict[str, Any]]:
    """Liste les périphériques Bluetooth audio appairés (casques / écouteurs)."""
    paired_out = run_cmd(["bluetoothctl", "devices", "Paired"], timeout=2.0)
    if not paired_out.strip():
        paired_out = run_cmd(["bluetoothctl", "devices"], timeout=2.0)
    res: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in paired_out.splitlines():
        m = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+(.+)", line.strip())
        if not m:
            continue
        mac, name = m.group(1).upper(), m.group(2).strip()
        if mac in seen:
            continue
        seen.add(mac)
        info = run_cmd(["bluetoothctl", "info", mac], timeout=1.5)
        is_audio = any(kw in info for kw in ("Audio Sink", "Headset", "Handsfree", "Icon: audio-"))
        if not is_audio:
            continue
        connected = "Connected: yes" in info
        bat_m = re.search(r"Battery Percentage:.*\((\d+)\)", info)
        res.append({
            "mac": mac,
            "name": name,
            "connected": connected,
            "battery": int(bat_m.group(1)) if bat_m else None,
        })
    res.sort(key=lambda d: (not d["connected"], d["name"].lower()))
    return res


# ---------------------------------------------------------------------------
# INTÉGRATION WAYBAR (mode Méga-Plugin unifié vs classique)
# ---------------------------------------------------------------------------

def apply_waybar_mode(unified: bool, interval: int = 3) -> bool:
    if not WAYBAR_CFG.is_file():
        return False
    try:
        data = json.loads(WAYBAR_CFG.read_text(encoding="utf-8"))
        # Sauvegarde initiale si absente
        bak = WAYBAR_CFG.with_name("config.jsonc.bak-pre-cc")
        if not bak.exists():
            shutil.copy2(WAYBAR_CFG, bak)

        mod_right = list(data.get("modules-right", []))
        if unified:
            # Retire les anciens modules redondants et insère custom/control-center
            new_right = [m for m in mod_right if m not in REPLACED_MODULES and m != "custom/control-center"]
            if "custom/power" in new_right:
                idx = new_right.index("custom/power")
                new_right.insert(idx, "custom/control-center")
            else:
                new_right.append("custom/control-center")
            data["modules-right"] = new_right
        else:
            # Restaure les modules individuels + garde custom/control-center à côté
            new_right = [m for m in mod_right if m != "custom/control-center"]
            anchor = new_right.index("custom/power") if "custom/power" in new_right else len(new_right)
            for mod in REPLACED_MODULES:
                if mod not in new_right:
                    new_right.insert(anchor, mod)
                    anchor += 1
            new_right.insert(anchor, "custom/control-center")
            data["modules-right"] = new_right

        local_bin = Path.home() / ".local" / "bin"
        data["custom/control-center"] = {
            "exec": f"{local_bin / 'macos-cc-waybar'} stream",
            "return-type": "json",
            "restart-interval": 2,
            "signal": WAYBAR_SIGNAL,
            "tooltip": True,
            "on-click": f"{local_bin / 'control-center-plugin'} --toggle",
            "on-click-right": f"{local_bin / 'control-center-plugin'} --settings",
            "on-scroll-up": f"{local_bin / 'macos-cc-waybar'} scroll-up",
            "on-scroll-down": f"{local_bin / 'macos-cc-waybar'} scroll-down",
        }

        WAYBAR_CFG.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        refresh_waybar(reload_config=True)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# AUTOMATISATION SECTEUR / BATTERIE
# ---------------------------------------------------------------------------

def is_ac_online() -> bool:
    return read_int("/sys/class/power_supply/AC/online", 1) == 1


def apply_automation_profile(state: str | None = None, cfg: dict[str, Any] | None = None, notify: bool | None = None) -> list[str]:
    """Applique les règles d'automatisation pour 'ac' ou 'battery' (ou l'état actuel si None)."""
    if cfg is None:
        cfg = load_config()
    auto = cfg.get("automation", {})
    if state is None:
        state = "ac" if is_ac_online() else "battery"

    rule_key = "on_ac" if state == "ac" else "on_battery"
    rules = auto.get(rule_key, {})
    applied: list[str] = []

    # 1. Mode de charge batterie Dell
    bmode = rules.get("battery_mode", "unchanged")
    if bmode in ("eco", "normal", "travel"):
        if set_battery_mode(bmode):
            bmap = {"eco": "Éco (50–80%)", "normal": "Normal (75–80%)", "travel": "Travel (95–100%)"}
            applied.append(f"Batterie : {bmap[bmode]}")

    # 2. Profil CPU
    pprof = rules.get("power_profile", "unchanged")
    if pprof in ("power-saver", "balanced", "performance"):
        if set_power_profile(pprof):
            pmap = {"power-saver": "Économie", "balanced": "Équilibré", "performance": "Performance"}
            applied.append(f"CPU : {pmap[pprof]}")

    # 3. Luminosité écran
    if rules.get("brightness_change", False):
        bri = max(5, min(100, int(rules.get("brightness", 50))))
        if set_brightness_pct(bri):
            applied.append(f"Écran : {bri}%")

    # 4. Fréquence écran eDP-1
    hz = rules.get("refresh_rate", "unchanged")
    if hz in ("48", "60"):
        if set_edp_refresh_rate(hz):
            applied.append(f"Fréquence : {hz} Hz")

    # 5. Son
    snd = rules.get("sound_action", "unchanged")
    if snd == "mute":
        subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        applied.append("Son : Muet")
    elif snd == "unmute":
        subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        applied.append("Son : Actif")
    elif snd == "set_volume":
        vol = max(0, min(100, int(rules.get("sound_volume", 50))))
        subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        set_volume_pct(vol)
        applied.append(f"Son : {vol}%")

    # 6. Wi-Fi
    wifi = rules.get("wifi", "unchanged")
    if wifi == "on":
        set_wifi_enabled(True)
        applied.append("Wi-Fi : Activé")
    elif wifi == "off":
        set_wifi_enabled(False)
        applied.append("Wi-Fi : Désactivé")

    # 7. Bluetooth
    bt = rules.get("bluetooth", "unchanged")
    if bt == "on":
        set_bluetooth_powered(True)
        applied.append("Bluetooth : Activé")
    elif bt == "off":
        set_bluetooth_powered(False)
        applied.append("Bluetooth : Désactivé")

    refresh_waybar(reload_config=False)

    lang = get_active_lang(cfg)
    should_notify = auto.get("notify", True) if notify is None else notify
    if should_notify and applied:
        title = t("notif_auto_ac", lang) if state == "ac" else t("notif_auto_bat", lang)
        send_notification(title, " • ".join(applied), icon="", sync_id="9913", cfg=cfg)
    return applied


def get_runtime_meta(lang: str | None = None) -> dict[str, str]:
    """Infos système & développeur pour l'onglet À propos / Aide."""
    lang = lang or get_active_lang()
    os_name = "Linux"
    for line in read_text("/etc/os-release").splitlines():
        if line.startswith("PRETTY_NAME="):
            os_name = line.split("=", 1)[1].strip().strip('"')
            break
    auto_state = run_cmd(["systemctl", "--user", "is-active", "macos-cc-automator.service"], timeout=1.5).strip() or "inactive"
    labwc_ver = run_cmd(["labwc", "--version"], timeout=1.5).strip().split("(")[0].strip() or "labwc"
    waybar_ver = run_cmd(["waybar", "--version"], timeout=1.5).strip() or "Waybar"
    return {
        "name": t("app_title", lang),
        "id": APP_ID,
        "version": APP_VERSION,
        "build": APP_BUILD,
        "developer": APP_DEVELOPER,
        "os": os_name,
        "kernel": platform.release(),
        "python": platform.python_version(),
        "compositor": labwc_ver,
        "waybar": waybar_ver,
        "automator": auto_state,
        "app_dir": str(APP_DIR),
        "config_file": str(CONFIG_FILE),
        "lang": lang,
    }


# ---------------------------------------------------------------------------
# NE PAS DÉRANGER (DND), MODE NUIT & MÉDIA (MPRIS)
# ---------------------------------------------------------------------------

def is_dnd_enabled(cfg: dict[str, Any] | None = None) -> bool:
    if cfg is None:
        cfg = load_config()
    return str(cfg.get("notifications_mode", "auto")) == "off"


def toggle_dnd() -> bool:
    cfg = load_config()
    if str(cfg.get("notifications_mode", "auto")) == "off":
        prev = str(cfg.get("prev_notifications_mode", "auto"))
        if prev == "off":
            prev = "auto"
        cfg["notifications_mode"] = prev
        enabled = False
    else:
        cfg["prev_notifications_mode"] = str(cfg.get("notifications_mode", "auto"))
        cfg["notifications_mode"] = "off"
        enabled = True
    save_config(cfg)

    # Synchronise dunst / mako s'ils sont installés
    if shutil.which("dunstctl"):
        subprocess.run(["dunstctl", "set-paused", "true" if enabled else "false"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    elif shutil.which("makoctl"):
        subprocess.run(["makoctl", "mode", "-a" if enabled else "-r", "do-not-disturb"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    refresh_waybar()
    return enabled


def get_night_light_status() -> dict[str, Any]:
    tool = "wlsunset" if shutil.which("wlsunset") else ("gammastep" if shutil.which("gammastep") else "")
    if not tool:
        return {"available": False, "active": False, "tool": ""}
    active = subprocess.run(["pgrep", "-x", tool], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
    return {"available": True, "active": active, "tool": tool}


def toggle_night_light() -> bool:
    st = get_night_light_status()
    if not st["available"]:
        return False
    tool = st["tool"]
    if st["active"]:
        subprocess.run(["pkill", "-x", tool], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return False
    if tool == "wlsunset":
        subprocess.Popen(["wlsunset", "-T", "4000", "-t", "3400"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["gammastep", "-O", "3800"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def get_media_status() -> dict[str, Any]:
    if not shutil.which("playerctl"):
        return {"available": False, "active": False, "status": "Stopped", "title": "", "artist": ""}
    status = run_cmd(["playerctl", "status"], timeout=1.0).strip()
    if status not in ("Playing", "Paused"):
        return {"available": True, "active": False, "status": "Stopped", "title": "", "artist": ""}
    title = run_cmd(["playerctl", "metadata", "--format", "{{title}}"], timeout=1.0).strip()
    artist = run_cmd(["playerctl", "metadata", "--format", "{{artist}}"], timeout=1.0).strip()
    return {"available": True, "active": True, "status": status, "title": title, "artist": artist}


def media_action(action: str) -> None:
    if action in ("play-pause", "previous", "next") and shutil.which("playerctl"):
        subprocess.run(["playerctl", action], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


# ---------------------------------------------------------------------------
# SNAPSHOT RAPIDE EN MÉMOIRE (/run/user/$UID/macos-cc-state.json)
# ---------------------------------------------------------------------------

def read_snapshot(max_age_s: float = 45.0) -> dict[str, Any] | None:
    try:
        if not STATE_SNAPSHOT_FILE.is_file():
            return None
        data = json.loads(STATE_SNAPSHOT_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and (time.time() - float(data.get("ts", 0))) < max_age_s:
            return data
    except Exception:
        pass
    return None


def write_snapshot(lang: str | None = None) -> dict[str, Any]:
    lang = lang or get_active_lang()
    pool = _get_snapshot_executor()
    f_wifi = pool.submit(get_wifi_stats, False)
    f_bt = pool.submit(get_bluetooth_stats, False)
    f_aud = pool.submit(get_audio_stats, False)
    f_pprof = pool.submit(get_power_profile)
    snap: dict[str, Any] = {
        "ts": time.time(),
        "wifi": f_wifi.result(),
        "bt": f_bt.result(),
        "audio": f_aud.result(),
        "power_profile": f_pprof.result(),
    }
    try:
        STATE_SNAPSHOT_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_SNAPSHOT_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_SNAPSHOT_FILE)
    except Exception:
        pass
    return snap


# ---------------------------------------------------------------------------
# CAFFEINE (systemd-inhibit idle:sleep, slots de 30 min ou infini)
# ---------------------------------------------------------------------------

CAFFEINE_PID_FILE = Path(f"/run/user/{os.getuid()}/macos-cc-caffeine.pid")
CAFFEINE_STATE_FILE = Path(f"/run/user/{os.getuid()}/macos-cc-caffeine.json")
CAFFEINE_SLOTS_MIN = (30, 60, 90, 120, 180, 240, 0)  # 0 = infini


def get_caffeine_status() -> dict[str, Any]:
    if not CAFFEINE_PID_FILE.is_file():
        CAFFEINE_STATE_FILE.unlink(missing_ok=True)
        return {"active": False, "remaining_min": None, "infinite": False}
    try:
        pid = int(CAFFEINE_PID_FILE.read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
    except Exception:
        CAFFEINE_PID_FILE.unlink(missing_ok=True)
        CAFFEINE_STATE_FILE.unlink(missing_ok=True)
        return {"active": False, "remaining_min": None, "infinite": False}

    until: float | None = None
    try:
        if CAFFEINE_STATE_FILE.is_file():
            st = json.loads(CAFFEINE_STATE_FILE.read_text(encoding="utf-8"))
            raw_until = st.get("until")
            until = float(raw_until) if raw_until is not None else None
    except Exception:
        until = None

    if until is None:
        return {"active": True, "remaining_min": None, "infinite": True}

    rem_s = until - time.time()
    if rem_s <= 0:
        CAFFEINE_PID_FILE.unlink(missing_ok=True)
        CAFFEINE_STATE_FILE.unlink(missing_ok=True)
        return {"active": False, "remaining_min": None, "infinite": False}
    return {"active": True, "remaining_min": max(1, int((rem_s + 59) // 60)), "infinite": False}


def is_caffeine_enabled() -> bool:
    return bool(get_caffeine_status()["active"])


def start_caffeine(minutes: int = 0, notify: bool = True) -> bool:
    stop_caffeine(notify=False)
    if not shutil.which("systemd-inhibit"):
        return False
    mins = max(0, int(minutes))
    sleep_arg = "infinity" if mins == 0 else str(mins * 60)
    proc = subprocess.Popen(
        [
            "systemd-inhibit",
            "--what=idle:sleep",
            "--who=Centre de Contrôle nEVOLYS",
            "--why=Caffeine mode active",
            "sleep",
            sleep_arg,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    CAFFEINE_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    CAFFEINE_PID_FILE.write_text(f"{proc.pid}\n", encoding="utf-8")
    until = None if mins == 0 else (time.time() + mins * 60)
    CAFFEINE_STATE_FILE.write_text(json.dumps({"pid": proc.pid, "minutes": mins, "until": until}) + "\n", encoding="utf-8")
    refresh_waybar()
    if notify:
        cfg = load_config()
        lang = get_active_lang(cfg)
        dur_lbl = t("caffeine_inf", lang) if mins == 0 else f"{mins} min"
        send_notification(t("caffeine", lang), t("caffeine_on_dur", lang, dur=dur_lbl), icon="", sync_id="9921", cfg=cfg)
    return True


def stop_caffeine(notify: bool = True) -> None:
    if CAFFEINE_PID_FILE.is_file():
        try:
            pid = int(CAFFEINE_PID_FILE.read_text(encoding="utf-8").strip())
            os.kill(pid, 15)
        except Exception:
            pass
    CAFFEINE_PID_FILE.unlink(missing_ok=True)
    CAFFEINE_STATE_FILE.unlink(missing_ok=True)
    refresh_waybar()
    if notify:
        cfg = load_config()
        lang = get_active_lang(cfg)
        send_notification(t("caffeine", lang), t("caffeine_off", lang), icon="", sync_id="9921", cfg=cfg)


def toggle_caffeine(minutes: int | None = None, notify: bool = True) -> bool:
    if is_caffeine_enabled():
        stop_caffeine(notify=notify)
        return False
    if minutes is None:
        cfg = load_config()
        minutes = int(cfg.get("caffeine_duration_min", 0))
    return start_caffeine(minutes=minutes, notify=notify)


# ---------------------------------------------------------------------------
# POMODORO (option activable, persistant dans /run/user/$UID/)
# ---------------------------------------------------------------------------

POMO_STATE_FILE = Path(f"/run/user/{os.getuid()}/macos-cc-pomodoro.json")


def _pomo_durations(cfg: dict[str, Any] | None = None) -> dict[str, int]:
    if cfg is None:
        cfg = load_config()
    return {
        "focus": max(1, int(cfg.get("pomodoro_work_min", 25))) * 60,
        "break": max(1, int(cfg.get("pomodoro_break_min", 5))) * 60,
        "long": max(1, int(cfg.get("pomodoro_long_break_min", 15))) * 60,
    }


def _save_pomo_state(st: dict[str, Any]) -> None:
    POMO_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    POMO_STATE_FILE.write_text(json.dumps(st) + "\n", encoding="utf-8")


def get_pomodoro_status(notify_transition: bool = True) -> dict[str, Any]:
    cfg = load_config()
    enabled = bool(cfg.get("pomodoro_enabled", False))
    durs = _pomo_durations(cfg)
    default_st = {
        "phase": "focus",
        "running": False,
        "end_ts": None,
        "remaining_s": durs["focus"],
        "completed": 0,
    }
    if not POMO_STATE_FILE.is_file():
        return {"enabled": enabled, **default_st}

    try:
        st = {**default_st, **json.loads(POMO_STATE_FILE.read_text(encoding="utf-8"))}
    except Exception:
        return {"enabled": enabled, **default_st}

    if st["running"] and st.get("end_ts") is not None:
        rem = int(round(float(st["end_ts"]) - time.time()))
        if rem <= 0:
            # Transition automatique de phase
            prev_phase = st["phase"]
            if prev_phase == "focus":
                st["completed"] = int(st.get("completed", 0)) + 1
                next_phase = "long" if (st["completed"] % 4 == 0) else "break"
                msg_key = "pomo_notif_focus"
            else:
                next_phase = "focus"
                msg_key = "pomo_notif_break"
            st["phase"] = next_phase
            st["running"] = False
            st["end_ts"] = None
            st["remaining_s"] = durs[next_phase]
            _save_pomo_state(st)
            if notify_transition and enabled:
                lang = get_active_lang(cfg)
                send_notification(t("pomo_title", lang), t(msg_key, lang), icon="", sync_id="9922", cfg=cfg)
        else:
            st["remaining_s"] = rem
    return {"enabled": enabled, **st}


def pomodoro_action(action: str) -> dict[str, Any]:
    cfg = load_config()
    durs = _pomo_durations(cfg)
    st = get_pomodoro_status(notify_transition=False)
    phase = st["phase"]

    if action == "toggle":
        if st["running"]:
            rem = max(0, int(round(float(st["end_ts"]) - time.time()))) if st.get("end_ts") else st["remaining_s"]
            st["running"] = False
            st["end_ts"] = None
            st["remaining_s"] = rem
        else:
            rem = max(1, int(st.get("remaining_s") or durs[phase]))
            st["running"] = True
            st["end_ts"] = time.time() + rem
            st["remaining_s"] = rem
    elif action == "reset":
        st["running"] = False
        st["end_ts"] = None
        st["remaining_s"] = durs[phase]
    elif action == "skip":
        if phase == "focus":
            st["completed"] = int(st.get("completed", 0)) + 1
            next_phase = "long" if (st["completed"] % 4 == 0) else "break"
        else:
            next_phase = "focus"
        st["phase"] = next_phase
        st["running"] = False
        st["end_ts"] = None
        st["remaining_s"] = durs[next_phase]

    _save_pomo_state({
        "phase": st["phase"],
        "running": st["running"],
        "end_ts": st["end_ts"],
        "remaining_s": st["remaining_s"],
        "completed": st["completed"],
    })
    refresh_waybar()
    return {"enabled": bool(cfg.get("pomodoro_enabled", False)), **st}


# ---------------------------------------------------------------------------
# CAPOT FERMÉ (systemd-logind) & ACTIONS POWER
# ---------------------------------------------------------------------------

VALID_LID_ACTIONS = ("suspend", "hibernate", "suspend-then-hibernate", "lock", "ignore", "poweroff")


def get_lid_policy() -> dict[str, str]:
    vals = {
        "battery": "suspend",
        "ac": "suspend",
        "docked": "ignore",
    }
    key_map = {
        "HandleLidSwitch": "battery",
        "HandleLidSwitchExternalPower": "ac",
        "HandleLidSwitchDocked": "docked",
    }
    files = ["/etc/systemd/logind.conf"] + sorted(glob.glob("/etc/systemd/logind.conf.d/*.conf"))
    for fpath in files:
        p = Path(fpath)
        if not p.is_file():
            continue
        try:
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                k = k.strip()
                v = v.strip()
                if k in key_map and v in VALID_LID_ACTIONS:
                    vals[key_map[k]] = v
        except Exception:
            pass
    return vals


def set_lid_policy(battery: str, ac: str, docked: str) -> tuple[bool, str]:
    if battery not in VALID_LID_ACTIONS or ac not in VALID_LID_ACTIONS or docked not in VALID_LID_ACTIONS:
        return False, "invalid action"
    if not Path(LID_HELPER).is_file():
        return False, "helper missing"
    res = subprocess.run(
        ["sudo", "-n", LID_HELPER, "set", battery, ac, docked],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if res.returncode != 0 and shutil.which("pkexec"):
        res = subprocess.run(
            ["pkexec", LID_HELPER, "set", battery, ac, docked],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    if res.returncode == 0:
        return True, "ok"
    return False, "auth failed"


def power_action(action: str) -> bool:
    """Exécute une action d'alimentation : lock, suspend, hibernate, logout, reboot, poweroff."""
    if action == "lock":
        if shutil.which("lxqt-leave"):
            subprocess.Popen(["lxqt-leave", "--lockscreen"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        if shutil.which("swaylock"):
            subprocess.Popen(["swaylock"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        return subprocess.run(["loginctl", "lock-session"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
    if action == "suspend":
        return subprocess.run(["systemctl", "suspend"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
    if action == "hibernate":
        return subprocess.run(["systemctl", "hibernate"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
    if action == "logout":
        if shutil.which("lxqt-leave"):
            subprocess.Popen(["lxqt-leave", "--logout"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        sid = os.environ.get("XDG_SESSION_ID", "")
        if sid:
            return subprocess.run(["loginctl", "terminate-session", sid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
        return False
    if action == "reboot":
        return subprocess.run(["systemctl", "reboot"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
    if action == "poweroff":
        return subprocess.run(["systemctl", "poweroff"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
    return False
