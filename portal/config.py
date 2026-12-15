"""Configuration handling for Print Station.

The config is a plain JSON file so the branch coordinator can edit it with
TextEdit if a cloud link or printer queue ever changes.
"""

from __future__ import annotations

import copy
import json
import os
import secrets

DEFAULT_CONFIG = {
    "brand": "Tanjim's Khan's Print Station",
    "subtitle": "SHSAT · Common Core · Regents",
    "host": "0.0.0.0",
    "port": 8080,
    "printer": {"preferred": "Kyocera_TASKalfa_MZ5001i"},
    "sources": {
        "drive": {
            "enabled": True,
            "folder_id": "1xQBSsX2REtiB4tjl9orbinXuoGJr8MtB",
            "label": "Fall 2026 - Common Core",
        },
        "dropbox": {
            "enabled": True,
            "url": (
                "https://www.dropbox.com/scl/fo/r3uwrcpsqevp9f8i9k4ct/"
                "AGcqyh0zX9mkbqbTULtLQKo?dl=0&rlkey=g6sipejc0g1grjkawuzitzw7m"
            ),
            "label": "SHSAT Weekly",
        },
    },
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
