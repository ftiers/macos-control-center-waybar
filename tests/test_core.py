#!/usr/bin/env python3
"""Tests unitaires core (stdlib unittest, zéro dépendance externe)."""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))

import i18n  # noqa: E402
import telemetry as tm  # noqa: E402
import updater  # noqa: E402


class TestI18n(unittest.TestCase):
    def test_parity_all_languages(self) -> None:
        base = set(i18n.STRINGS["fr"].keys())
        self.assertGreaterEqual(len(base), 200)
        for code in ("en", "es", "de", "it"):
            keys = set(i18n.STRINGS[code].keys())
            self.assertEqual(base, keys, f"Key mismatch for {code}")


class TestDynamicIcons(unittest.TestCase):
    def test_brightness_icons(self) -> None:
        self.assertEqual(tm.brightness_icon_and_color(10)[0], "")
        self.assertEqual(tm.brightness_icon_and_color(35)[0], "")
        self.assertEqual(tm.brightness_icon_and_color(65), ("", "#f5f5f7"))
        self.assertEqual(tm.brightness_icon_and_color(95), ("", "#ffd60a"))

    def test_volume_icons(self) -> None:
        self.assertEqual(tm.volume_icon_and_color(50, True)[0], "")
        self.assertEqual(tm.volume_icon_and_color(0, False)[0], "")
        self.assertEqual(tm.volume_icon_and_color(30, False)[0], "")
        self.assertEqual(tm.volume_icon_and_color(65, False), ("", "#f5f5f7"))
        self.assertEqual(tm.volume_icon_and_color(90, False), ("", "#64d2ff"))
        self.assertEqual(tm.volume_icon_and_color(120, False), ("", "#ff9f0a"))


class TestDisplayParsing(unittest.TestCase):
    SAMPLE_WLR = """HDMI-A-1 "Dell Inc. DELL P2219H ABC123 (HDMI-A-1)"
  Enabled: yes
  Modes:
    1920x1080 px, 60.000000 Hz (preferred, current)
    1920x1080 px, 60.000000 Hz
    1920x1080 px, 50.000000 Hz
eDP-1 "AU Optronics 0xFCB2 (eDP-1)"
  Enabled: yes
  Modes:
    1920x1200 px, 60.026001 Hz (preferred, current)
    1920x1200 px, 48.021000 Hz
"""

    def test_parse_displays_and_dedup(self) -> None:
        with (
            mock.patch.object(tm.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}" if name == "wlr-randr" else None),
            mock.patch.object(tm, "run_cmd", return_value=self.SAMPLE_WLR),
        ):
            info = tm.get_display_info(lang="fr")
        self.assertEqual(info["edp_hz"], "60")
        self.assertEqual(len(info["outputs"]), 2)
        hdmi = info["outputs"][0]
        edp = info["outputs"][1]
        self.assertEqual(hdmi["name"], "HDMI-A-1")
        self.assertEqual(len(hdmi["modes"]), 2)
        self.assertEqual(edp["name"], "eDP-1")
        self.assertEqual(len(edp["modes"]), 2)

    def test_parse_xrandr_and_kscreen_outputs(self) -> None:
        xr_sample = """Screen 0: minimum 320 x 200, current 3840 x 1200, maximum 16384 x 16384
eDP-1 connected primary 1920x1200+0+0 (normal left inverted right x axis y axis) 300mm x 190mm
   1920x1200     60.03*+  48.02
HDMI-1 connected 1920x1080+1920+0 (normal left inverted right x axis y axis) 530mm x 300mm
   1920x1080     60.00*+  59.94    50.00
"""
        xr = tm._parse_xrandr_outputs(xr_sample, "fr")
        self.assertEqual(len(xr["outputs"]), 2)
        self.assertEqual(xr["edp_hz"], "60")
        self.assertEqual(xr["outputs"][0]["current_spec"], "1920x1200@60.03Hz")
        self.assertEqual(xr["outputs"][1]["name"], "HDMI-1")

        ks_sample = json.dumps({
            "outputs": [
                {
                    "name": "eDP-1",
                    "connected": True,
                    "enabled": True,
                    "currentModeId": "1",
                    "preferredModes": ["1"],
                    "modes": [
                        {"id": "1", "size": {"width": 1920, "height": 1200}, "refreshRate": 60.0},
                        {"id": "2", "size": {"width": 1920, "height": 1200}, "refreshRate": 48.0},
                    ],
                }
            ]
        })
        ks = tm._parse_kscreen_outputs(ks_sample, "fr")
        self.assertEqual(len(ks["outputs"]), 1)
        self.assertEqual(ks["edp_hz"], "60")
        self.assertEqual(ks["outputs"][0]["modes"][0]["current"], True)


class TestBluetoothCardParsing(unittest.TestCase):
    def test_detect_a2dp_and_hfp_profiles(self) -> None:
        sample_cards = [
            {
                "name": "bluez_card.AA_BB_CC_DD_EE_FF",
                "active_profile": "headset-head-unit-msbc",
                "properties": {
                    "device.description": "Test Buds",
                    "device.string": "AA:BB:CC:DD:EE:FF",
                },
                "profiles": {
                    "off": {"available": True},
                    "a2dp-sink-aac": {"available": True},
                    "headset-head-unit-msbc": {"available": True},
                },
            }
        ]
        with mock.patch.object(tm, "_pactl_json", return_value=sample_cards):
            cards = tm.get_bt_audio_cards()
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["mode"], "hfp")
        self.assertEqual(cards[0]["best_a2dp"], "a2dp-sink-aac")
        self.assertEqual(cards[0]["best_hfp"], "headset-head-unit-msbc")


class TestPomodoro(unittest.TestCase):
    def test_pomodoro_full_cycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "pomo.json"
            with mock.patch.object(tm, "POMO_STATE_FILE", pfile), mock.patch.object(tm, "refresh_waybar"):
                st = tm.pomodoro_action("toggle")
                self.assertTrue(st["running"])
                self.assertEqual(st["phase"], "focus")

                st = tm.pomodoro_action("skip")
                self.assertEqual(st["phase"], "break")
                self.assertEqual(st["completed"], 1)

                # Complète jusqu'à 4 focus -> pause longue
                for _ in range(3):
                    tm.pomodoro_action("skip")  # back to focus
                    st = tm.pomodoro_action("skip")  # to break/long
                self.assertEqual(st["completed"], 4)
                self.assertEqual(st["phase"], "long")

                st = tm.pomodoro_action("reset")
                self.assertFalse(st["running"])


class TestSnapshotCache(unittest.TestCase):
    def test_read_snapshot_fresh_and_stale(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sf = Path(td) / "snap.json"
            with mock.patch.object(tm, "STATE_SNAPSHOT_FILE", sf):
                sf.write_text(json.dumps({"ts": time.time(), "power_profile": "balanced"}), encoding="utf-8")
                self.assertEqual(tm.read_snapshot(max_age_s=5.0)["power_profile"], "balanced")
                sf.write_text(json.dumps({"ts": time.time() - 30.0, "power_profile": "balanced"}), encoding="utf-8")
                self.assertIsNone(tm.read_snapshot(max_age_s=5.0))


    def test_bluetooth_icons(self) -> None:
        self.assertEqual(tm.bluetooth_icon_and_color(False, False), ("", "#6e6e73", False))
        self.assertEqual(tm.bluetooth_icon_and_color(True, False), ("", "#d1d1d6", False))
        self.assertEqual(tm.bluetooth_icon_and_color(True, True), ("", "#0a84ff", True))


class TestUpdater(unittest.TestCase):
    def test_version_parse_and_compare(self) -> None:
        self.assertEqual(updater.parse_version("v1.8.7"), (1, 8, 7))
        self.assertEqual(updater.parse_version("1.10"), (1, 10))
        self.assertEqual(updater.parse_build("2026.12.30-r24"), (2026, 12, 30, 24))
        self.assertEqual(updater.get_interval_seconds("daily"), 86400)
        self.assertEqual(updater.get_interval_seconds("weekly"), 7 * 86400)
        self.assertEqual(updater.get_interval_seconds("monthly"), 30 * 86400)
        self.assertEqual(updater.get_interval_seconds("unknown"), 86400)
        self.assertEqual(updater.normalize_channel("beta"), "beta")
        self.assertEqual(updater.normalize_channel("BETA"), "beta")
        self.assertEqual(updater.normalize_channel("production"), "production")
        self.assertEqual(updater.normalize_channel("unknown"), "production")
        self.assertEqual(updater.get_channel_branch("production"), "main")
        self.assertEqual(updater.get_channel_branch("beta"), "beta")
        self.assertTrue(updater.get_raw_telemetry_url("beta").endswith("/beta/src/telemetry.py"))
        self.assertTrue(updater.get_raw_telemetry_url("production").endswith("/main/src/telemetry.py"))
        self.assertTrue(updater.is_newer_version("v1.8.7", "1.8.6"))
        self.assertTrue(updater.is_newer_version("1.10.0", "1.8.7"))
        self.assertFalse(updater.is_newer_version("v1.8.7", "1.8.7"))
        self.assertFalse(updater.is_newer_version("v1.8.6", "1.8.7"))

    def test_version_and_build_compare(self) -> None:
        # Même version, build plus récent -> mise à jour disponible
        self.assertTrue(updater.is_newer_release("1.8.7", "2026.12.30-r25", "1.8.7", "2026.12.30-r24"))
        # Même version, même build -> à jour
        self.assertFalse(updater.is_newer_release("1.8.7", "2026.12.30-r24", "1.8.7", "2026.12.30-r24"))
        # Même version, build plus ancien -> pas de mise à jour
        self.assertFalse(updater.is_newer_release("1.8.7", "2026.12.30-r23", "1.8.7", "2026.12.30-r24"))
        # Version supérieure, build plus ancien -> mise à jour disponible
        self.assertTrue(updater.is_newer_release("1.8.8", "2026.01.01-r1", "1.8.7", "2026.12.30-r24"))
        # Extraction depuis src/telemetry.py
        v, b = updater.parse_remote_telemetry_meta('APP_VERSION = "1.8.7"\nAPP_BUILD = "2026.12.30-r25"\n')
        self.assertEqual((v, b), ("1.8.7", "2026.12.30-r25"))

    def test_cached_update_status(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cf = Path(td) / "upd.json"
            with mock.patch.object(updater, "UPDATE_CACHE_FILE", cf):
                st = updater.get_cached_update_status("1.8.7", "2026.12.30-r24")
                self.assertFalse(st["update_available"])
                cf.write_text(
                    json.dumps({
                        "checked_ts": time.time(),
                        "latest": "1.8.7",
                        "latest_build": "2026.12.30-r25",
                        "tag": "v1.8.7",
                        "update_available": True,
                    }),
                    encoding="utf-8",
                )
                st2 = updater.get_cached_update_status("1.8.7", "2026.12.30-r24")
                self.assertTrue(st2["update_available"])
                st3 = updater.get_cached_update_status("1.8.7", "2026.12.30-r25")
                self.assertFalse(st3["update_available"])


class TestConfigCacheAndVersion(unittest.TestCase):
    def test_app_version(self) -> None:
        self.assertEqual(tm.APP_VERSION, "1.8.8")

    def test_load_config_mtime_cache_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cf = Path(td) / "config.json"
            cf.write_text(json.dumps({"refresh_interval": 7}), encoding="utf-8")
            with mock.patch.object(tm, "CONFIG_FILE", cf):
                with mock.patch.object(tm, "_CFG_CACHE_MTIME_NS", None), mock.patch.object(tm, "_CFG_CACHE_DATA", None):
                    c1 = tm.load_config()
                    self.assertEqual(c1["refresh_interval"], 7)
                    c1["refresh_interval"] = 999
                    c2 = tm.load_config()
                    self.assertEqual(c2["refresh_interval"], 7)
                    # Force a distinct mtime on disk
                    st = cf.stat()
                    cf.write_text(json.dumps({"refresh_interval": 11}), encoding="utf-8")
                    import os
                    os.utime(cf, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
                    c3 = tm.load_config()
                    self.assertEqual(c3["refresh_interval"], 11)


if __name__ == "__main__":
    unittest.main()
