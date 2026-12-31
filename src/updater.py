#!/usr/bin/env python3
"""Vérification et installation des mises à jour GitHub (version + build, stdlib uniquement)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

GITHUB_REPO = "ftiers/macos-control-center-waybar"
TAGS_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/tags?per_page=20"
RAW_TELEMETRY_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/src/telemetry.py"
UPDATE_CHANNELS: dict[str, str] = {
    "production": "main",
    "beta": "beta",
}
DEFAULT_CHANNEL = "production"
UPDATE_CACHE_FILE = Path(f"/tmp/macos-cc-update-{os.getuid()}.json")
UPDATE_INTERVALS_S: dict[str, int] = {
    "daily": 24 * 3600,
    "weekly": 7 * 24 * 3600,
    "monthly": 30 * 24 * 3600,
}
CHECK_INTERVAL_S = UPDATE_INTERVALS_S["daily"]


def normalize_channel(channel: str | None) -> str:
    """Normalise le canal de mise à jour ('production' ou 'beta', défaut: production)."""
    raw = str(channel or DEFAULT_CHANNEL).strip().lower()
    return raw if raw in UPDATE_CHANNELS else DEFAULT_CHANNEL


def get_channel_branch(channel: str | None) -> str:
    """Retourne la branche Git associée au canal ('main' pour production, 'beta' pour beta)."""
    return UPDATE_CHANNELS[normalize_channel(channel)]


def get_raw_telemetry_url(channel: str | None) -> str:
    """Retourne l'URL raw GitHub de src/telemetry.py pour le canal demandé."""
    branch = get_channel_branch(channel)
    return f"https://raw.githubusercontent.com/{GITHUB_REPO}/{branch}/src/telemetry.py"


def get_interval_seconds(freq: str | None) -> int:
    """Retourne l'intervalle en secondes pour 'daily', 'weekly' ou 'monthly' (défaut: daily)."""
    return UPDATE_INTERVALS_S.get(str(freq or "daily"), CHECK_INTERVAL_S)


def parse_version(raw: str) -> tuple[int, ...]:
    """Convertit 'v1.8.7' ou '1.8.7' en tuple d'entiers (1, 8, 7)."""
    cleaned = str(raw).strip().lstrip("vV")
    parts = [int(x) for x in re.findall(r"\d+", cleaned)[:4]]
    return tuple(parts) if parts else (0,)


def parse_build(raw: str) -> tuple[int, ...]:
    """Convertit '2026.12.30-r24' en tuple d'entiers (2026, 12, 30, 24)."""
    parts = [int(x) for x in re.findall(r"\d+", str(raw).strip())[:6]]
    return tuple(parts) if parts else (0,)


def _cmp_tuples(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    length = max(len(a), len(b))
    ap = a + (0,) * (length - len(a))
    bp = b + (0,) * (length - len(b))
    return (ap > bp) - (ap < bp)


def is_newer_version(remote: str, local: str) -> bool:
    """Retourne True si la version distante est strictement supérieure à la locale."""
    return _cmp_tuples(parse_version(remote), parse_version(local)) > 0


def is_newer_release(
    remote_version: str,
    remote_build: str,
    local_version: str,
    local_build: str = "",
) -> bool:
    """Retourne True si (remote_version, remote_build) > (local_version, local_build)."""
    vc = _cmp_tuples(parse_version(remote_version), parse_version(local_version))
    if vc != 0:
        return vc > 0
    if remote_build and local_build:
        return _cmp_tuples(parse_build(remote_build), parse_build(local_build)) > 0
    return False


def format_ver_build(version: str, build: str = "") -> str:
    """Formate '1.8.7' + '2026.12.30-r24' -> '1.8.7 (2026.12.30-r24)'."""
    return f"{version} ({build})" if build else version


def parse_remote_telemetry_meta(source: str) -> tuple[str, str]:
    """Extrait (APP_VERSION, APP_BUILD) depuis le contenu de src/telemetry.py."""
    mv = re.search(r'(?m)^APP_VERSION\s*=\s*["\']([^"\']+)["\']', source)
    mb = re.search(r'(?m)^APP_BUILD\s*=\s*["\']([^"\']+)["\']', source)
    return (mv.group(1).strip() if mv else "", mb.group(1).strip() if mb else "")


def get_cached_update_status(
    current_version: str = "",
    current_build: str = "",
    channel: str | None = None,
) -> dict[str, Any]:
    """Lecture instantanée du cache local (sans réseau ni fork)."""
    req_channel = normalize_channel(channel) if channel is not None else ""
    default: dict[str, Any] = {
        "checked_ts": 0.0,
        "current": current_version,
        "current_build": current_build,
        "latest": current_version,
        "latest_build": current_build,
        "tag": "",
        "channel": req_channel or DEFAULT_CHANNEL,
        "update_available": False,
        "error": "",
    }
    try:
        if not UPDATE_CACHE_FILE.is_file():
            return default
        data = json.loads(UPDATE_CACHE_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default
        cached_channel = normalize_channel(data.get("channel", DEFAULT_CHANNEL))
        if req_channel and cached_channel != req_channel:
            return default
        latest = str(data.get("latest", "")) or current_version
        latest_build = str(data.get("latest_build", ""))
        if current_version:
            avail = is_newer_release(latest, latest_build, current_version, current_build)
        else:
            avail = bool(data.get("update_available", False))
        return {
            "checked_ts": float(data.get("checked_ts", 0.0)),
            "current": current_version or str(data.get("current", "")),
            "current_build": current_build or str(data.get("current_build", "")),
            "latest": latest,
            "latest_build": latest_build,
            "tag": str(data.get("tag", "")),
            "channel": cached_channel,
            "update_available": avail,
            "error": str(data.get("error", "")),
        }
    except Exception:
        return default


def _write_cache(payload: dict[str, Any]) -> None:
    try:
        UPDATE_CACHE_FILE.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:
        pass


def clear_update_cache() -> None:
    try:
        UPDATE_CACHE_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def check_for_updates(
    current_version: str,
    current_build: str = "",
    force: bool = False,
    interval_s: int | None = None,
    timeout: float = 5.0,
    channel: str = DEFAULT_CHANNEL,
) -> dict[str, Any]:
    """Vérifie la version et le build distants sur GitHub selon interval_s et channel."""
    now = time.time()
    ch = normalize_channel(channel)
    branch = get_channel_branch(ch)
    ttl = CHECK_INTERVAL_S if interval_s is None else max(60, int(interval_s))
    cached = get_cached_update_status(current_version, current_build, channel=ch)
    if not force and cached["checked_ts"] > 0 and (now - cached["checked_ts"]) < ttl:
        return cached

    result: dict[str, Any] = {
        "checked_ts": now,
        "current": current_version,
        "current_build": current_build,
        "latest": current_version,
        "latest_build": current_build,
        "tag": "",
        "channel": ch,
        "update_available": False,
        "error": "",
    }
    headers = {"User-Agent": f"control-center-plugin/{current_version}"}
    remote_ver = ""
    remote_build = ""
    best_tag = ""

    try:
        # 1. Lecture directe de APP_VERSION et APP_BUILD sur la branche du canal
        req_raw = urllib.request.Request(get_raw_telemetry_url(ch), headers=headers)
        with urllib.request.urlopen(req_raw, timeout=timeout) as resp:
            remote_ver, remote_build = parse_remote_telemetry_meta(resp.read().decode("utf-8", errors="ignore"))

        # 2. Tag le plus récent (uniquement sur le canal production)
        if ch == "production":
            try:
                req_tags = urllib.request.Request(
                    TAGS_API_URL,
                    headers={**headers, "Accept": "application/vnd.github+json"},
                )
                with urllib.request.urlopen(req_tags, timeout=timeout) as resp:
                    tags = json.loads(resp.read().decode("utf-8"))
                if isinstance(tags, list):
                    version_tags = [
                        str(item.get("name", "")).strip()
                        for item in tags
                        if isinstance(item, dict) and re.match(r"^v?\d+\.\d+", str(item.get("name", "")).strip())
                    ]
                    if version_tags:
                        best_tag = max(version_tags, key=parse_version)
            except Exception:
                best_tag = ""
        else:
            best_tag = branch

        if not remote_ver and best_tag and ch == "production":
            remote_ver = best_tag.lstrip("vV")
        if remote_ver:
            result["latest"] = remote_ver
            result["latest_build"] = remote_build
            result["tag"] = best_tag or (f"v{remote_ver}" if ch == "production" else branch)
            result["update_available"] = is_newer_release(remote_ver, remote_build, current_version, current_build)
    except Exception as exc:
        result["error"] = str(exc)[:160]
        if cached["latest"] and cached["checked_ts"] > 0:
            result["latest"] = cached["latest"]
            result["latest_build"] = cached["latest_build"]
            result["tag"] = cached["tag"]
            result["update_available"] = is_newer_release(
                cached["latest"], cached["latest_build"], current_version, current_build
            )

    _write_cache(result)
    return result


def _find_git_repo_root() -> Path | None:
    """Retourne la racine du dépôt git si src/ est exécuté depuis un clone."""
    src_dir = Path(__file__).resolve().parent
    repo_root = src_dir.parent
    if (repo_root / ".git").exists():
        return repo_root
    return None


def _safe_extract_tar(tar: tarfile.TarFile, dest: Path) -> None:
    dest_resolved = dest.resolve()
    for member in tar.getmembers():
        target = (dest_resolved / member.name).resolve()
        if not str(target).startswith(str(dest_resolved) + os.sep) and target != dest_resolved:
            raise ValueError(f"Unsafe tar path: {member.name}")
    tar.extractall(dest_resolved)


def install_update(tag: str, channel: str = DEFAULT_CHANNEL) -> tuple[bool, str]:
    """Télécharge et installe la mise à jour depuis la branche du canal (git pull ou archive GitHub)."""
    ch = normalize_channel(channel)
    branch = get_channel_branch(ch)
    repo_root = _find_git_repo_root()
    if repo_root is not None:
        try:
            dirty = subprocess.run(
                ["git", "-C", str(repo_root), "status", "--porcelain"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if dirty.returncode == 0 and dirty.stdout.strip():
                return False, "Modifications locales non commitées dans le dépôt git."
            fetch_args = ["git", "-C", str(repo_root), "fetch", "origin", branch]
            if ch == "production":
                fetch_args.insert(4, "--tags")
            fetch = subprocess.run(
                fetch_args,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if fetch.returncode != 0:
                return False, (fetch.stderr or fetch.stdout or "Échec de git fetch").strip()[:200]
            cur_branch = subprocess.run(
                ["git", "-C", str(repo_root), "rev-parse", "--abbrev-ref", "HEAD"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if cur_branch.returncode == 0 and cur_branch.stdout.strip() != branch:
                has_local = subprocess.run(
                    ["git", "-C", str(repo_root), "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
                    capture_output=True,
                    timeout=10,
                )
                if has_local.returncode == 0:
                    co = subprocess.run(
                        ["git", "-C", str(repo_root), "checkout", branch],
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                else:
                    co = subprocess.run(
                        ["git", "-C", str(repo_root), "checkout", "-b", branch, f"origin/{branch}"],
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                if co.returncode != 0:
                    return False, (co.stderr or co.stdout or f"Échec de git checkout {branch}").strip()[:200]
            pull = subprocess.run(
                ["git", "-C", str(repo_root), "pull", "--ff-only", "origin", branch],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if pull.returncode != 0:
                return False, (pull.stderr or pull.stdout or "Échec de git pull").strip()[:200]
            clear_update_cache()
            return True, f"Mis à jour vers {tag or branch} ({ch})."
        except Exception as exc:
            return False, str(exc)[:200]

    # Mode installation par copie : archive de la branche du canal (cohérent avec get_raw_telemetry_url)
    url = f"https://github.com/{GITHUB_REPO}/archive/refs/heads/{branch}.tar.gz"
    try:
        with tempfile.TemporaryDirectory(prefix="macos-cc-upd-") as td:
            td_path = Path(td)
            archive = td_path / "update.tar.gz"
            req = urllib.request.Request(url, headers={"User-Agent": "control-center-plugin-updater"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                archive.write_bytes(resp.read())
            with tarfile.open(archive, "r:gz") as tar:
                _safe_extract_tar(tar, td_path)
            install_scripts = list(td_path.glob("*/install.sh"))
            if not install_scripts:
                return False, "Script install.sh introuvable dans l'archive."
            res = subprocess.run(
                ["bash", str(install_scripts[0])],
                cwd=str(install_scripts[0].parent),
                capture_output=True,
                text=True,
                timeout=90,
            )
            if res.returncode != 0:
                return False, (res.stderr or res.stdout or "Échec de install.sh").strip()[:200]
            clear_update_cache()
            return True, f"Mis à jour vers {tag or branch} ({ch})."
    except Exception as exc:
        return False, str(exc)[:200]
