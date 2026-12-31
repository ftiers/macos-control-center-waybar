#!/usr/bin/env python3
"""Module Waybar unifié style Centre de Contrôle macOS."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import telemetry as tm
import updater


def span(text: str, color: str | None = None, bold: bool = False) -> str:
    esc = html.escape(text, quote=False)
    attrs = []
    if color:
        attrs.append(f'foreground="{color}"')
    if bold:
        attrs.append('weight="600"')
    if attrs:
        return f"<span {' '.join(attrs)}>{esc}</span>"
    return esc


def emit_status() -> None:
    cfg = tm.load_config()
    lang = tm.get_active_lang(cfg)
    tr = lambda k, **kw: tm.t(k, lang=lang, **kw)
    items = cfg["bar_items"]
    compact = bool(cfg.get("compact_mode", False))
    hide_fan_zero = bool(cfg.get("hide_fan_when_zero", True))

    # Lecture instantanée du snapshot maintenu par macos-cc-automator (fallback parallèle si absent)
    snap = tm.read_snapshot(max_age_s=45.0)
    if snap is not None:
        wifi = snap["wifi"]
        bt = snap["bt"]
        aud = snap["audio"]
        pprof = snap["power_profile"]
    else:
        with ThreadPoolExecutor(max_workers=4) as pool:
            f_wifi = pool.submit(tm.get_wifi_stats, False)
            f_bt = pool.submit(tm.get_bluetooth_stats, False)
            f_aud = pool.submit(tm.get_audio_stats, False)
            f_pprof = pool.submit(tm.get_power_profile)
            wifi = f_wifi.result()
            bt = f_bt.result()
            aud = f_aud.result()
            pprof = f_pprof.result()

    # Sondes sysfs / procfs ultra-rapides (< 3 ms chacune)
    bri = tm.get_brightness()
    cpu = tm.get_cpu_stats()
    ram = tm.get_ram_stats()
    th = tm.get_thermal_and_fan(lang=lang)
    bat = tm.get_battery_stats(lang=lang)

    dnd = tm.is_dnd_enabled(cfg)
    caff = tm.get_caffeine_status()
    pomo = tm.get_pomodoro_status(notify_transition=False)
    upd = updater.get_cached_update_status(
        tm.APP_VERSION,
        tm.APP_BUILD,
        channel=updater.normalize_channel(cfg.get("update_channel", "production")),
    )
    update_avail = bool(upd.get("update_available", False))

    segments: list[str] = []
    classes: list[str] = ["macos-cc"]

    # Wi-Fi
    if items.get("wifi", True):
        if not wifi["enabled"]:
            segments.append(span("", "#6e6e73"))
        elif wifi["connected"]:
            c = "#64d2ff" if wifi["signal"] >= 50 else "#ff9f0a"
            segments.append(span("", c))
        else:
            segments.append(span("", "#98989d"))

    # Bluetooth (icône distincte si connecté vs non connecté / éteint)
    if items.get("bluetooth", True):
        bt_icon, bt_col, bt_bold = tm.bluetooth_icon_and_color(bt["powered"], bt["connected"])
        segments.append(span(bt_icon, bt_col, bold=bt_bold))

    # Luminosité (icône + couleur dynamiques selon le % réel)
    if items.get("brightness", True) and bri["available"]:
        b_icon, b_col = tm.brightness_icon_and_color(bri["pct"])
        txt = b_icon if compact else f"{b_icon} {bri['pct']}%"
        segments.append(span(txt, b_col))

    # Son / Volume (icône + couleur dynamiques selon le % réel)
    if items.get("volume", True):
        v = aud["volume"]
        v_icon, v_col = tm.volume_icon_and_color(v, aud["muted"])
        if aud["muted"]:
            txt = v_icon if compact else f"{v_icon} {tr('muted')}"
        else:
            txt = v_icon if compact else f"{v_icon} {v}%"
        segments.append(span(txt, v_col))

    # CPU + Température
    show_cpu = items.get("cpu", True)
    show_temp = items.get("cpu_temp", True)
    if show_cpu or show_temp:
        temp_i = th["cpu_temp_int"]
        if temp_i >= 85:
            c_cpu = "#ff453a"
        elif temp_i >= 72 or cpu["usage_int"] >= 80:
            c_cpu = "#ff9f0a"
        else:
            c_cpu = "#e5e5ea"
        parts = []
        if show_cpu:
            parts.append(f" {cpu['usage_int']}%" if not compact else "")
        if show_temp and temp_i > 0 and not compact:
            parts.append(f"{temp_i}°")
        segments.append(span(" ".join(parts), c_cpu))

    # RAM
    if items.get("ram", True):
        c_ram = "#ff453a" if ram["pct"] >= 90 else ("#ff9f0a" if ram["pct"] >= 75 else "#d1d1d6")
        txt = "" if compact else f" {ram['pct']}%"
        segments.append(span(txt, c_ram))

    # Ventilateur
    if items.get("fan", True):
        rpm = th["fan_rpm"]
        if rpm > 0 or not hide_fan_zero:
            txt = "" if compact else f" {rpm}"
            segments.append(span(txt, "#64d2ff" if rpm > 0 else "#8e8e93"))

    # Profil CPU
    if items.get("power_profile", True):
        pmap = {
            "performance": ("", "#ff9f0a"),
            "balanced": ("", "#64d2ff"),
            "power-saver": ("", "#30d158"),
        }
        p_icon, p_col = pmap.get(pprof, ("", "#64d2ff"))
        segments.append(span(p_icon, p_col))

    # Batterie (icône état + icône niveau réel + %)
    if items.get("battery", True) and bat.get("present"):
        mode_colors = {"normal": "#64d2ff", "eco": "#30d158", "travel": "#ff9f0a"}
        b_col = mode_colors.get(bat["mode"], "#64d2ff")
        is_crit = bat["status"] == "Discharging" and bat["capacity"] <= 15
        if is_crit:
            b_col = "#ff453a"
            classes.append("critical")
        b_txt = f"{bat['state_icon']} {bat['level_icon']}" if compact else f"{bat['state_icon']} {bat['level_icon']} {bat['capacity']}%"
        segments.append(span(b_txt, b_col, bold=(bat["status"] == "Charging" or is_crit)))

    # Icône Centre de Contrôle macOS (+ indicateurs Pomodoro / Caffeine / DND si actifs)
    if pomo.get("enabled") and (pomo["running"] or pomo["phase"] != "focus"):
        mm, ss = divmod(max(0, int(pomo["remaining_s"])), 60)
        p_col = "#ff453a" if pomo["phase"] == "focus" else "#30d158"
        segments.append(span(f" {mm:02d}:{ss:02d}", p_col, bold=pomo["running"]))
    if caff["active"]:
        c_txt = " ∞" if caff["infinite"] else f" {caff['remaining_min']}m"
        segments.append(span(c_txt, "#ff9f0a"))
    if dnd:
        segments.append(span("", "#bf5af2"))
    if items.get("cc_icon", True) or not segments:
        if update_avail:
            classes.append("update-available")
            segments.append(span("", "#ff453a", bold=True))
        else:
            segments.append(span("", "#f5f5f7"))

    bar_text = "   ".join(segments)

    # Infobulle globale multilingue
    pprof_lbl = {
        "performance": tr("cpu_perf_full"),
        "balanced": tr("cpu_bal_full"),
        "power-saver": tr("cpu_eco_full"),
    }.get(pprof, pprof)
    wifi_line = f"{wifi['ssid']} ({wifi['signal']}%)" if wifi["connected"] else (tr("wb_wifi_on_disc") if wifi["enabled"] else tr("disabled"))
    bt_line = ", ".join(bt["connected_names"]) if bt["connected"] else (tr("enabled") if bt["powered"] else tr("disabled"))
    aud_line = tr("muted") if aud["muted"] else f"{aud['volume']}%"
    mic_line = tr("mic_muted") if aud["mic_muted"] else f"{tr('mic')} {aud.get('mic_volume', 100)}%"
    aud_line += f" • {mic_line}"

    tip_lines = [
        f"<b>{html.escape(tr('wb_title'), quote=False)}</b>",
        f"{tr('wifi')} : {html.escape(wifi_line, quote=False)}",
        f"{tr('bluetooth')} : {html.escape(bt_line, quote=False)}",
        f"{tr('screen')} : {bri['pct']}%  |  {tr('sound')} : {aud_line}",
        f"CPU : {cpu['usage_int']}% ({cpu['max_mhz']} MHz) • {th['cpu_temp']:.0f}°C  |  {tr('wb_profile')} : {pprof_lbl}",
        f"RAM : {ram['used_gb']}/{ram['total_gb']} {tr('gb')} ({ram['pct']}%)  |  {tr('fan')} : {th['fan_rpm']} RPM",
    ]
    if bat.get("present"):
        b_line = f"{tr('battery')} : {bat['capacity']}% — {bat['status_fr']} ({bat['power_str']})"
        if bat["time_str"]:
            b_line += f" • {bat['time_str']}"
        tip_lines.append(html.escape(b_line, quote=False))
        tip_lines.append(
            f"{tr('wb_charge_mode')} : {html.escape(bat['mode_label'], quote=False)}  |  {tr('health')} : {bat['health_pct']}% ({bat['cycles']} {tr('cycles')})"
        )
        if bat["temp_c"] is not None:
            tip_lines.append(
                f"{tr('energy')} : {bat['cur_wh']}/{bat['full_wh']} Wh ({bat['volt_v']} V • {bat['amp_a']} A) • {bat['temp_c']}°C"
            )
    if caff["active"]:
        dur_s = tr("caffeine_inf") if caff["infinite"] else f"{caff['remaining_min']} min"
        tip_lines.append(f" {tr('caffeine_on_dur', dur=dur_s)}")
    if pomo.get("enabled"):
        mm, ss = divmod(max(0, int(pomo["remaining_s"])), 60)
        ph_lbl = tr("pomo_focus") if pomo["phase"] == "focus" else (tr("pomo_long") if pomo["phase"] == "long" else tr("pomo_break"))
        tip_lines.append(f" {ph_lbl} : {mm:02d}:{ss:02d} (#{pomo['completed']})")
    if update_avail:
        cur_lbl = updater.format_ver_build(tm.APP_VERSION, tm.APP_BUILD)
        lat_lbl = updater.format_ver_build(str(upd.get("latest", "")), str(upd.get("latest_build", "")))
        tip_lines.append(
            f"<span foreground=\"#ff453a\"><b>⬆ {html.escape(tr('upd_available', cur=cur_lbl, latest=lat_lbl), quote=False)}</b></span>"
        )
    tip_lines.append("")
    tip_lines.append(tr("wb_click_left"))
    tip_lines.append(tr("wb_click_right"))
    scroll_tgt = tr("wb_scroll_vol") if cfg.get("scroll_action") == "volume" else tr("wb_scroll_bri")
    tip_lines.append(tr("wb_scroll", target=scroll_tgt))

    print(
        json.dumps(
            {
                "text": bar_text,
                "tooltip": "\n".join(tip_lines),
                "class": classes,
            },
            ensure_ascii=False,
        )
    )


def handle_scroll(direction: int) -> None:
    cfg = tm.load_config()
    if cfg.get("scroll_action", "volume") == "brightness":
        bri = tm.get_brightness()
        if bri["available"]:
            tm.set_brightness_pct(bri["pct"] + direction * 5)
    else:
        tm.adjust_volume(direction * 5)


def run_stream() -> None:
    """Mode flux continu (0 fork Python par refresh) pour Waybar."""
    import signal
    import threading

    wakeup = threading.Event()
    stopping = threading.Event()

    def _wake(_sig=None, _frame=None) -> None:
        wakeup.set()

    def _stop(_sig=None, _frame=None) -> None:
        stopping.set()
        wakeup.set()

    signal.signal(signal.SIGUSR1, _wake)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    while not stopping.is_set():
        try:
            emit_status()
            sys.stdout.flush()
        except BrokenPipeError:
            break
        except Exception:
            pass
        cfg = tm.load_config()
        interval = max(1, int(cfg.get("refresh_interval", 3)))
        wakeup.wait(timeout=interval)
        wakeup.clear()


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "stream":
        run_stream()
    elif cmd == "status":
        emit_status()
    elif cmd == "scroll-up":
        handle_scroll(+1)
    elif cmd == "scroll-down":
        handle_scroll(-1)
    else:
        emit_status()


if __name__ == "__main__":
    main()
