#!/usr/bin/env python3
"""Daemon d'automatisation & snapshot haute vitesse pour le Centre de Contrôle macOS (v1.8.6).

- Thread 1 : udevadm monitor power_supply (0 % CPU au repos) -> profils branché/débranché
- Thread 2 : pactl subscribe (0 % CPU au repos) -> profils son & micro dès connexion d'un casque BT
- Thread 3 : snapshot atomique dans /run/user/$UID/macos-cc-state.json toutes les 15 s
             pour que Waybar s'affiche en < 50 ms sans spawner nmcli/bluetoothctl/powerprofilesctl.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import telemetry as tm
import updater


def update_check_loop() -> None:
    """Vérifie périodiquement les mises à jour GitHub selon la fréquence configurée (jour/semaine/mois)."""
    time.sleep(20.0)
    while True:
        try:
            cfg = tm.load_config()
            interval_s = updater.get_interval_seconds(cfg.get("update_check_interval", "daily"))
            channel = updater.normalize_channel(cfg.get("update_channel", "production"))
            res = updater.check_for_updates(
                tm.APP_VERSION,
                tm.APP_BUILD,
                force=False,
                interval_s=interval_s,
                channel=channel,
            )
            if res.get("update_available"):
                tm.refresh_waybar()
        except Exception:
            pass
        time.sleep(3600.0)


def snapshot_loop() -> None:
    """Maintient /run/user/$UID/macos-cc-state.json frais avec un faible impact batterie."""
    while True:
        try:
            tm.write_snapshot()
            tm.get_pomodoro_status(notify_transition=True)
        except Exception:
            pass
        time.sleep(15.0)


def watch_bt_audio_loop() -> None:
    """Surveille l'apparition de nouvelles cartes bluez_card.* via pactl subscribe."""
    pactl = shutil.which("pactl") or "/usr/bin/pactl"
    if not Path(pactl).is_file():
        return

    seen_cards: set[str] = {c["name"] for c in tm.get_bt_audio_cards()}
    env = os.environ.copy()
    env["LC_ALL"] = "C"

    while True:
        try:
            proc = subprocess.Popen(
                [pactl, "subscribe"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                env=env,
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                low = line.lower()
                if "on card" not in low:
                    continue
                if "'remove'" in low:
                    seen_cards = {c["name"] for c in tm.get_bt_audio_cards()}
                    tm.write_snapshot()
                    tm.refresh_waybar(reload_config=False)
                    continue
                if "'new'" in low:
                    time.sleep(1.2)
                    cur_cards = tm.get_bt_audio_cards()
                    cur_names = {c["name"] for c in cur_cards}
                    added = cur_names - seen_cards
                    seen_cards = cur_names
                    for cname in added:
                        cfg = tm.load_config()
                        if cfg.get("automation", {}).get("on_bt_audio", {}).get("enabled", True):
                            tm.apply_bt_audio_automation(card_name=cname, cfg=cfg)
                    tm.write_snapshot()
                    tm.refresh_waybar(reload_config=False)
        except Exception:
            time.sleep(3.0)


def watch_power_loop() -> None:
    last_ac = tm.is_ac_online()

    cfg = tm.load_config()
    auto = cfg.get("automation", {})
    if auto.get("enabled", True) and auto.get("apply_on_startup", False):
        tm.apply_automation_profile("ac" if last_ac else "battery", cfg=cfg)

    udevadm = shutil.which("udevadm") or "/usr/bin/udevadm"
    if Path(udevadm).is_file():
        while True:
            proc: subprocess.Popen[str] | None = None
            try:
                proc = subprocess.Popen(
                    [udevadm, "monitor", "--udev", "--subsystem-match=power_supply"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                )
                assert proc.stdout is not None
                for _line in proc.stdout:
                    cur_ac = tm.is_ac_online()
                    if cur_ac != last_ac:
                        last_ac = cur_ac
                        time.sleep(1.3)
                        if tm.is_ac_online() != cur_ac:
                            continue
                        cfg = tm.load_config()
                        if cfg.get("automation", {}).get("enabled", True):
                            tm.apply_automation_profile("ac" if cur_ac else "battery", cfg=cfg)
                        tm.write_snapshot()
            except Exception:
                pass
            finally:
                if proc is not None and proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2)
                    except Exception:
                        pass
            time.sleep(3.0)
    else:
        while True:
            time.sleep(2.5)
            cur_ac = tm.is_ac_online()
            if cur_ac != last_ac:
                last_ac = cur_ac
                time.sleep(1.3)
                if tm.is_ac_online() != cur_ac:
                    continue
                cfg = tm.load_config()
                if cfg.get("automation", {}).get("enabled", True):
                    tm.apply_automation_profile("ac" if cur_ac else "battery", cfg=cfg)
                tm.write_snapshot()


def main() -> None:
    args = sys.argv[1:]
    if "--apply-now" in args:
        print("Applied:", tm.apply_automation_profile(None))
    elif "--apply-bt" in args:
        print("Applied BT:", tm.apply_bt_audio_automation(None))
    elif "--apply" in args:
        idx = args.index("--apply")
        target = args[idx + 1] if idx + 1 < len(args) else None
        print("Applied:", tm.apply_automation_profile(target))
    else:
        threading.Thread(target=snapshot_loop, daemon=True).start()
        threading.Thread(target=watch_bt_audio_loop, daemon=True).start()
        threading.Thread(target=update_check_loop, daemon=True).start()
        watch_power_loop()


if __name__ == "__main__":
    main()
