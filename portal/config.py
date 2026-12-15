"""Configuration handling for Print Station.

The config is a plain JSON file so the branch coordinator can edit it with
TextEdit if a cloud link or printer queue ever changes.
"""

from __future__ import annotations

import copy
import json
import os
import re
import secrets

DEFAULT_CONFIG = {
    "brand": "Tanjim's Khan's Print Station",
    "subtitle": "SHSAT · Common Core · Regents",
    "host": "0.0.0.0",
    "port": 8080,
    "printer": {"preferred": "Kyocera_TASKalfa_MZ5001i"},
    "sources": [
        {
            "id": "drive",
            "type": "drive",
            "enabled": True,
            "folder_id": "1xQBSsX2REtiB4tjl9orbinXuoGJr8MtB",
            "label": "Fall 2026 - Common Core",
        },
        {
            "id": "dropbox",
            "type": "dropbox",
            "enabled": True,
            "url": (
                "https://www.dropbox.com/scl/fo/r3uwrcpsqevp9f8i9k4ct/"
                "AGcqyh0zX9mkbqbTULtLQKo?dl=0&rlkey=g6sipejc0g1grjkawuzitzw7m"
            ),
            "label": "SHSAT Weekly",
        },
    ],
    "sync": {
        "ttl_minutes": 360,
        "request_delay_ms": 150,
        "max_drive_folders": 1000,
        "max_dropbox_zip_mb": 500,
    },
    "printing": {
        "copies_max": 99,
        "pages_max": 1500,
        "lines_max": 25,
        "dedupe_seconds": 3,
        "dry_run": False,
        "request_timeout": 120,
        "default_options": {
            "duplex": "DuplexNoTumble",
            "staple": "None",
            "output": "Tray1",
            "paper": "auto",
            "tray": "auto",
            "media": "auto",
            "quality": "Normal",
            "fit": True,
        },
    },
    "access": {"admin_key": "", "require_name": False, "print_per_minute": 12},
    "paths": {"data": "data", "cache": "data/cache"},
    "cache": {"max_files_mb": 3000, "max_thumbs_mb": 500},
}




def source_list(cfg: dict) -> list[dict]:
    """Return the configured folder sources in display order."""
    raw = cfg.get("sources", [])
    if not isinstance(raw, list):
        return []
    return [source for source in raw if isinstance(source, dict) and source.get("id")]


def source_by_id(cfg: dict, source_id: str) -> dict | None:
    for source in source_list(cfg):
        if source.get("id") == source_id:
            return source
    return None


def _normalise_sources(raw) -> tuple[list[dict], bool]:
    """Migrate the old ``sources`` object to a list and fill required fields."""
    changed = False
    items: list[dict] = []
    if isinstance(raw, dict):
        changed = True
        for key, value in raw.items():
            if isinstance(value, dict):
                entry = dict(value)
                entry["id"] = str(entry.get("id") or key)
                items.append(entry)
    elif isinstance(raw, list):
        items = [dict(value) for value in raw if isinstance(value, dict)]
        if len(items) != len(raw):
            changed = True
    else:
        return copy.deepcopy(DEFAULT_CONFIG["sources"]), True

    out: list[dict] = []
    for entry in items:
        source_id = str(entry.get("id") or "").strip()
        if not source_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", source_id):
            changed = True
            continue
        entry["id"] = source_id
        source_type = entry.get("type")
        if source_type not in ("drive", "dropbox"):
            if entry.get("folder_id") or source_id == "drive":
                source_type = "drive"
            elif entry.get("url") or source_id == "dropbox":
                source_type = "dropbox"
            if source_type in ("drive", "dropbox"):
                entry["type"] = source_type
                changed = True
            else:
                changed = True
                continue
        if "enabled" not in entry:
            entry["enabled"] = True
            changed = True
        if not entry.get("label"):
            entry["label"] = "Google Drive" if source_type == "drive" else "Dropbox"
            changed = True
        if source_type == "drive" and not entry.get("folder_id"):
            changed = True
            continue
        if source_type == "dropbox" and not entry.get("url"):
            changed = True
            continue
        out.append(entry)

    seen: set[str] = set()
    deduped: list[dict] = []
    for entry in out:
        if entry["id"] in seen:
            changed = True
            continue
        seen.add(entry["id"])
        deduped.append(entry)
    return deduped, changed


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def new_config() -> dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["access"]["admin_key"] = secrets.token_urlsafe(18)
    return cfg


def load(path: str, create: bool = True) -> dict:
    """Load config from *path*, creating a default one if missing."""
    path = os.path.abspath(path)
    if not os.path.exists(path):
        if not create:
            raise FileNotFoundError(path)
        cfg = new_config()
        save(path, cfg)
        return cfg
    with open(path, "r", encoding="utf-8") as fh:
        user = json.load(fh)
    cfg = _merge(DEFAULT_CONFIG, user)
    changed = False
    # Existing installs stored sources as an object keyed by "drive"/"dropbox".
    # Normalise to a list so the admin page can add and remove folder links.
    sources, sources_changed = _normalise_sources(cfg.get("sources"))
    cfg["sources"] = sources
    if sources_changed:
        changed = True
    # Existing installs saved the old brand into config.json; rebrand them once.
    if cfg.get("brand") in ("", "SHSAT Print Station"):
        cfg["brand"] = DEFAULT_CONFIG["brand"]
        changed = True
    if cfg.get("subtitle") in ("", "Fall 2026 - Common Core"):
        cfg["subtitle"] = DEFAULT_CONFIG["subtitle"]
        changed = True
    if not cfg.get("access", {}).get("admin_key"):
        cfg.setdefault("access", {})["admin_key"] = secrets.token_urlsafe(18)
        changed = True
    if changed:
        save(path, cfg)
    return cfg


def save(path: str, cfg: dict) -> None:
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def data_dir(cfg: dict, base: str) -> str:
    return os.path.join(base, cfg["paths"]["data"])


def cache_dir(cfg: dict, base: str) -> str:
    return os.path.join(base, cfg["paths"]["cache"])
