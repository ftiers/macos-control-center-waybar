#!/usr/bin/env python3
"""Vérification et installation des mises à jour GitHub (stdlib uniquement)."""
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
UPDATE_CACHE_FILE = Path(f"/tmp/macos-cc-update-{os.getuid()}.json")
CHECK_INTERVAL_S = 6 * 3600  # 6 heures


def parse_version(raw: str) -> tuple[int, ...]:
    """Convertit 'v1.8.7' ou '1.8.7' en tuple d'entiers (1, 8, 7)."""
    cleaned = str(raw).strip().lstrip("vV")
    parts = [int(x) for x in re.findall(r"\d+", cleaned)[:4]]
    return tuple(parts) if parts else (0,)


def is_newer_version(remote: str, local: str) -> bool:
    """Retourne True si la version distante est strictement supérieure à la locale."""
    r = parse_version(remote)
    l = parse_version(local)
    length = max(len(r), len(l))
    r = r + (0,) * (length - len(r))
    l = l + (0,) * (length - len(l))
    return r > l


def get_cached_update_status(current_version: str = "") -> dict[str, Any]:
    """Lecture instantanée du cache local (sans réseau ni fork)."""
    default: dict[str, Any] = {
        "checked_ts": 0.0,
        "current": current_version,
        "latest": current_version,
        "tag": "",
        "update_available": False,
        "error": "",
    }
    try:
        if not UPDATE_CACHE_FILE.is_file():
            return default
        data = json.loads(UPDATE_CACHE_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default
        latest = str(data.get("latest", ""))
        if current_version and latest:
            avail = is_newer_version(latest, current_version)
        else:
            avail = bool(data.get("update_available", False))
        return {
            "checked_ts": float(data.get("checked_ts", 0.0)),
            "current": current_version or str(data.get("current", "")),
            "latest": latest or current_version,
            "tag": str(data.get("tag", "")),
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


def check_for_updates(current_version: str, force: bool = False, timeout: float = 5.0) -> dict[str, Any]:
    """Vérifie le dernier tag sur GitHub (avec cache de 6 h sauf force=True)."""
    now = time.time()
    cached = get_cached_update_status(current_version)
    if not force and cached["checked_ts"] > 0 and (now - cached["checked_ts"]) < CHECK_INTERVAL_S:
        return cached

    result: dict[str, Any] = {
        "checked_ts": now,
        "current": current_version,
        "latest": current_version,
        "tag": "",
        "update_available": False,
        "error": "",
    }
    try:
        req = urllib.request.Request(
            TAGS_API_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"macos-control-center/{current_version}",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            tags = json.loads(resp.read().decode("utf-8"))
        if isinstance(tags, list) and tags:
            version_tags = []
            for item in tags:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name", "")).strip()
                if re.match(r"^v?\d+\.\d+", name):
                    version_tags.append(name)
            if version_tags:
                best_tag = max(version_tags, key=parse_version)
                latest = best_tag.lstrip("vV")
                result["tag"] = best_tag
                result["latest"] = latest
                result["update_available"] = is_newer_version(latest, current_version)
    except Exception as exc:
        result["error"] = str(exc)[:160]
        # Garde le dernier résultat valide en cas d'erreur réseau transitoire
        if cached["latest"] and cached["checked_ts"] > 0:
            result["latest"] = cached["latest"]
            result["tag"] = cached["tag"]
            result["update_available"] = cached["update_available"]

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


def install_update(tag: str) -> tuple[bool, str]:
    """Télécharge et installe la mise à jour (git pull --ff-only si clone, sinon archive GitHub)."""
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
            fetch = subprocess.run(
                ["git", "-C", str(repo_root), "fetch", "--tags", "origin"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if fetch.returncode != 0:
                return False, (fetch.stderr or fetch.stdout or "Échec de git fetch").strip()[:200]
            pull = subprocess.run(
                ["git", "-C", str(repo_root), "pull", "--ff-only", "origin", "main"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if pull.returncode != 0:
                return False, (pull.stderr or pull.stdout or "Échec de git pull").strip()[:200]
            clear_update_cache()
            return True, f"Mis à jour vers {tag or 'main'}."
        except Exception as exc:
            return False, str(exc)[:200]

    # Mode installation par copie : téléchargement de l'archive du tag GitHub
    if not tag or not re.match(r"^v?\d+\.\d+[\w.-]*$", tag):
        return False, "Tag de mise à jour invalide."
    url = f"https://github.com/{GITHUB_REPO}/archive/refs/tags/{tag}.tar.gz"
    try:
        with tempfile.TemporaryDirectory(prefix="macos-cc-upd-") as td:
            td_path = Path(td)
            archive = td_path / "update.tar.gz"
            req = urllib.request.Request(url, headers={"User-Agent": "macos-control-center-updater"})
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
            return True, f"Mis à jour vers {tag}."
    except Exception as exc:
        return False, str(exc)[:200]
