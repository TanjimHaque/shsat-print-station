"""Dropbox shared-folder adapter.

A Dropbox shared link supports ``?dl=1``, which returns the whole folder as a
zip.  The branch library is small (tens of MB), so a periodic zip sync is by
far the simplest reliable approach and needs no API credentials.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import shutil
import time
import urllib.parse
import zipfile

from .. import net
from ..convert import OFFICE_EXTS

PATH_SEP = " / "
_SKIP = re.compile(r"(^|/)(__MACOSX|\.DS_Store|\._)")


def _with_dl(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if k != "dl"]
    query.append(("dl", "1"))
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), parts.fragment)
    )


def _iso(ts: float) -> str:
    try:
        return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return ""


def sync(config: dict, cache_root: str, source: dict) -> dict:
    """Download + extract one shared folder.

    Returns ``{"root": <absolute dir>, "files": [...], "label": <label>}``.
    Each source gets its own folder under ``cache/dropbox/<source id>``.
    """
    source_id = source["id"]
    url = _with_dl(source["url"])
    label = source.get("label") or "Dropbox"
    max_bytes = int(config.get("sync", {}).get("max_dropbox_zip_mb", 500)) * 1024 * 1024
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(cache_root, "dropbox", source_id)
    os.makedirs(base, exist_ok=True)
    tmp_zip = os.path.join(base, f".{stamp}.zip.part")
    tmp_dir = os.path.join(base, f".{stamp}.unpack")
    final_dir = os.path.join(base, stamp)

    try:
        net.download(url, tmp_zip, max_bytes=max_bytes, timeout=600)
        if not zipfile.is_zipfile(tmp_zip):
            with open(tmp_zip, "rb") as fh:
                head = fh.read(300).decode("utf-8", "replace")
            raise ValueError(
                "Dropbox did not return a zip (is the shared link still valid?): "
                + head.replace("\n", " ")[:120]
            )
        os.makedirs(tmp_dir, exist_ok=True)
        with zipfile.ZipFile(tmp_zip) as zf:
            root_real = os.path.realpath(tmp_dir)
            for info in zf.infolist():
                if info.is_dir() or _SKIP.search(info.filename):
                    continue
                target = os.path.realpath(os.path.join(tmp_dir, info.filename))
                if not (target == root_real or target.startswith(root_real + os.sep)):
                    continue  # zip-slip guard
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 256)
        os.replace(tmp_dir, final_dir)
    finally:
        for path in (tmp_zip, tmp_dir):
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            elif os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass

    files: list[dict] = []
    for dirpath, _dirnames, filenames in os.walk(final_dir):
        for filename in filenames:
            if filename.startswith("."):
                continue
            full = os.path.join(dirpath, filename)
            rel = os.path.relpath(full, final_dir)
            rel_parts = rel.split(os.sep)
            rel_dir = PATH_SEP.join(rel_parts[:-1])
            folder_path = f"{label}{PATH_SEP}{rel_dir}" if rel_dir else label
            folder_name = rel_parts[-2] if len(rel_parts) > 1 else label
            ext = os.path.splitext(filename)[1].lower()
            printable = ext == ".pdf" or ext in OFFICE_EXTS
            try:
                stat = os.stat(full)
            except OSError:
                continue
            files.append(
                {
                    "id": source_id + ":" + hashlib.sha1(rel.encode("utf-8")).hexdigest(),
                    "remote_id": hashlib.sha1(rel.encode("utf-8")).hexdigest(),
                    "folder_path": folder_path,
                    "folder_name": folder_name,
                    "name": filename,
                    "ext": ext,
                    "size": stat.st_size,
                    "modified": _iso(stat.st_mtime),
                    "mime": "application/pdf" if printable else None,
                    "printable": printable,
                    "why": None if printable else f"{ext or 'file'} cannot be printed here",
                    "rel_path": rel,
                    "meta_json": None,
                }
            )
    return {"root": final_dir, "files": files, "label": label}


def cleanup_roots(cache_root: str, source_id: str, keep_root: str) -> None:
    """Delete older extracted copies for one Dropbox source."""
    base = os.path.join(cache_root, "dropbox", source_id)
    keep = os.path.abspath(keep_root)
    try:
        entries = os.listdir(base)
    except OSError:
        return
    for entry in entries:
        if entry.startswith("."):
            continue
        full = os.path.abspath(os.path.join(base, entry))
        if full == keep:
            continue
        if os.path.isdir(full):
            shutil.rmtree(full, ignore_errors=True)
        else:
            try:
                os.remove(full)
            except OSError:
                pass


def build_folders(rows: list[dict], label: str, source_id: str = "dropbox") -> list[dict]:
    """Derive the folder tree from the file rows."""
    paths: set[str] = {label}
    for row in rows:
        folder = row["folder_path"]
        parts = folder.split(PATH_SEP)
        for i in range(1, len(parts) + 1):
            paths.add(PATH_SEP.join(parts[:i]))
    folders = []
    for path in sorted(paths):
        parts = path.split(PATH_SEP)
        folders.append(
            {
                "id": source_id + ":" + path,
                "path": path,
                "parent_path": PATH_SEP.join(parts[:-1]),
                "name": parts[-1],
                "depth": len(parts) - 1,
                "modified": "",
            }
        )
    return folders
