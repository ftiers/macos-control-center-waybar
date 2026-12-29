#!/usr/bin/env python3
"""Analyse en fond des mises à jour amont (prérequis & modules) pour macos-control-center-waybar.

Interroge les API publiques PyPI / GitHub Releases, compare au fichier
.github/upstream-baseline.json et génère un rapport Markdown (+ sortie JSON).
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BASELINE_FILE = ROOT / ".github" / "upstream-baseline.json"
REPORT_FILE = Path(os.environ.get("REPORT_PATH", "/tmp/upstream_report.md"))

KEYWORDS = (
    "breaking",
    "deprecat",
    "removed",
    "rename",
    "windowrule",
    "rc.xml",
    "custom/",
    "waybar",
    "wpctl",
    "pactl",
    "json",
    "bluez",
    "a2dp",
    "hfp",
    "pyqt6",
    "qt6",
)

DEPS: list[dict[str, Any]] = [
    {
        "id": "pyqt6",
        "name": "PyQt6",
        "type": "pypi",
        "package": "PyQt6",
        "repo_files": ["src/control_center_ui.py", "src/notifier.py"],
    },
    {
        "id": "waybar",
        "name": "Waybar",
        "type": "github",
        "repo": "Alexays/Waybar",
        "repo_files": ["src/waybar_module.py", "examples/waybar-config.jsonc", "examples/waybar-style.css"],
    },
    {
        "id": "labwc",
        "name": "labwc",
        "type": "github",
        "repo": "labwc/labwc",
        "repo_files": ["install.sh", "examples/labwc-rc.xml"],
    },
    {
        "id": "wireplumber",
        "name": "WirePlumber (wpctl)",
        "type": "github",
        "repo": "PipeWire/wireplumber",
        "repo_files": ["src/telemetry.py"],
    },
    {
        "id": "pipewire",
        "name": "PipeWire (pactl)",
        "type": "github",
        "repo": "PipeWire/pipewire",
        "repo_files": ["src/telemetry.py", "src/power_automator.py"],
    },
    {
        "id": "bluez",
        "name": "BlueZ (bluetoothctl)",
        "type": "github_tag",
        "repo": "bluez/bluez",
        "repo_files": ["src/telemetry.py", "src/power_automator.py"],
    },
    {
        "id": "playerctl",
        "name": "playerctl (MPRIS)",
        "type": "github",
        "repo": "altdesktop/playerctl",
        "repo_files": ["src/telemetry.py"],
    },
    {
        "id": "fontawesome",
        "name": "Font Awesome",
        "type": "github",
        "repo": "FortAwesome/Font-Awesome",
        "repo_files": ["src/waybar_module.py", "src/control_center_ui.py", "src/i18n.py"],
    },
]


def fetch_json(url: str) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "macos-control-center-waybar-upstream-watch",
    }
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_dep(dep: dict[str, Any]) -> dict[str, Any]:
    try:
        if dep["type"] == "pypi":
            data = fetch_json(f"https://pypi.org/pypi/{dep['package']}/json")
            ver = str(data["info"]["version"])
            return {
                "ok": True,
                "version": ver,
                "url": f"https://pypi.org/project/{dep['package']}/{ver}/",
                "notes": str(data["info"].get("summary", "")),
            }
        if dep["type"] == "github":
            data = fetch_json(f"https://api.github.com/repos/{dep['repo']}/releases/latest")
            ver = str(data.get("tag_name") or data.get("name") or "")
            return {
                "ok": True,
                "version": ver,
                "url": str(data.get("html_url") or f"https://github.com/{dep['repo']}/releases"),
                "notes": str(data.get("body") or ""),
            }
        if dep["type"] == "github_tag":
            data = fetch_json(f"https://api.github.com/repos/{dep['repo']}/tags?per_page=1")
            ver = str(data[0]["name"]) if isinstance(data, list) and data else ""
            return {
                "ok": True,
                "version": ver,
                "url": f"https://github.com/{dep['repo']}/tags",
                "notes": "",
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": "unknown type"}


def find_alerts(notes: str) -> list[str]:
    low = notes.lower()
    hits = [kw for kw in KEYWORDS if kw in low]
    # Déduplique en gardant l'ordre
    return list(dict.fromkeys(hits))[:6]


def main() -> int:
    update_baseline = "--init-baseline" in sys.argv
    baseline: dict[str, str] = {}
    if BASELINE_FILE.is_file():
        baseline = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))

    updates: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    new_baseline = dict(baseline)

    for dep in DEPS:
        res = check_dep(dep)
        if not res.get("ok"):
            errors.append({"name": dep["name"], "error": res.get("error", "unknown")})
            continue
        latest = res["version"]
        old = baseline.get(dep["id"], "")
        if update_baseline or not old:
            new_baseline[dep["id"]] = latest
            continue
        if latest and latest != old:
            updates.append({
                "id": dep["id"],
                "name": dep["name"],
                "old": old,
                "new": latest,
                "url": res["url"],
                "alerts": find_alerts(res.get("notes", "")),
                "files": dep["repo_files"],
            })

    if update_baseline:
        BASELINE_FILE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE_FILE.write_text(json.dumps(new_baseline, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Baseline updated: {len(new_baseline)} entries -> {BASELINE_FILE}")
        return 0

    lines = ["## 🔍 Analyse hebdomadaire des prérequis & modules amont", ""]
    if updates:
        lines.append(f"**{len(updates)} changement(s) détecté(s)** par rapport à `.github/upstream-baseline.json` :\n")
        lines.append("| Dépendance | Baseline | Dernière version | Fichiers à vérifier | Mots-clés repérés |")
        lines.append("|---|---|---|---|---|")
        for u in updates:
            files_md = ", ".join(f"`{f}`" for f in u["files"])
            alerts_md = ", ".join(f"`{a}`" for a in u["alerts"]) if u["alerts"] else "—"
            lines.append(f"| **{u['name']}** | `{u['old']}` | [`{u['new']}`]({u['url']}) | {files_md} | {alerts_md} |")
        lines.append("")
        lines.append("### Actions recommandées")
        lines.append("1. Vérifier les notes de version liées ci-dessus (en particulier les changements d'options CLI, JSON `pactl`/`waybar` ou XML `labwc`).")
        lines.append("2. Adapter le code si nécessaire et vérifier la CI (`ci.yml`).")
        lines.append("3. Mettre à jour `.github/upstream-baseline.json` une fois validé.")
    else:
        lines.append("Aucune nouvelle version amont détectée par rapport à la baseline actuelle.")

    if errors:
        lines.append("")
        lines.append("<details><summary>Sources temporairement injoignables</summary>\n")
        for e in errors:
            lines.append(f"- **{e['name']}** : `{e['error']}`")
        lines.append("\n</details>")

    report = "\n".join(lines) + "\n"
    REPORT_FILE.write_text(report, encoding="utf-8")
    print(report)

    # Sorties GitHub Actions
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"has_updates={'true' if updates else 'false'}\n")
            f.write(f"update_count={len(updates)}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
