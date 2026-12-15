"""Google Drive public-folder adapter.

Google's public folder pages can be listed anonymously through the
``embeddedfolderview`` endpoint.  This keeps the print station usable without
OAuth credentials; the parser is intentionally isolated so a future Drive API
adapter can replace it.
"""

from __future__ import annotations

import datetime as dt
import html as html_mod
import os
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

from .. import net
from ..convert import OFFICE_EXTS

LIST_URL = "https://drive.google.com/embeddedfolderview?id={folder_id}#list"
FILE_URL = "https://drive.google.com/uc?export=download&id={file_id}"
FILE_URL_CONFIRM = (
    "https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
)

GOOGLE_EXPORT = {
    "application/vnd.google-apps.document": (
        "https://docs.google.com/document/d/{file_id}/export?format=pdf"
    ),
    "application/vnd.google-apps.spreadsheet": (
        "https://docs.google.com/spreadsheets/d/{file_id}/export?format=pdf"
    ),
    "application/vnd.google-apps.presentation": (
        "https://docs.google.com/presentation/d/{file_id}/export/pdf"
    ),
    "application/vnd.google-apps.drawing": (
        "https://docs.google.com/drawings/d/{file_id}/export/pdf"
    ),
}

_ENTRY_ID = re.compile(r'id="entry-([A-Za-z0-9_-]{10,})"')
_TITLE = re.compile(r'<div class="flip-entry-title">(.*?)</div>', re.S)
_MODIFIED = re.compile(r'<div class="flip-entry-last-modified"><div>(.*?)</div>', re.S)
_MIME = re.compile(r'drive-thirdparty\.googleusercontent\.com/16/type/([^"?]+)')
_TAGS = re.compile(r"<[^>]+>")

PATH_SEP = " / "


def _clean(text: str) -> str:
    return html_mod.unescape(_TAGS.sub("", text or "")).strip()


def _norm_date(raw: str) -> str:
    raw = _clean(raw)
    if not raw:
        return ""
    raw = raw.replace("\u202f", " ")
    candidates = [
        ("%b %d, %Y", False),
        ("%b %d", True),
        ("%Y-%m-%d", False),
        ("%m/%d/%y", False),
        ("%m/%d/%Y", False),
    ]
    for fmt, no_year in candidates:
        try:
            parsed = dt.datetime.strptime(raw, fmt)
        except ValueError:
            continue
        if no_year:
            today = dt.datetime.now()
            parsed = parsed.replace(year=today.year)
            if parsed > today + dt.timedelta(days=1):
                parsed = parsed.replace(year=today.year - 1)
        return parsed.strftime("%Y-%m-%d")
    return raw


def parse_listing(html: str) -> tuple[list[dict], list[dict]]:
    """Parse one folder listing into (subfolders, files)."""
    folders: list[dict] = []
    files: list[dict] = []
    for chunk in html.split('<div class="flip-entry"')[1:]:
        idm = _ENTRY_ID.search(chunk)
        if not idm:
            continue
        entry_id = idm.group(1)
        title_m = _TITLE.search(chunk)
        if not title_m:
            continue
        title = _clean(title_m.group(1))
        modified = _norm_date(_MODIFIED.search(chunk).group(1)) if _MODIFIED.search(chunk) else ""
        is_folder = "/drive/folders/" in chunk
        is_file = "/file/d/" in chunk
        if is_folder:
            folders.append({"id": entry_id, "name": title, "modified": modified})
        elif is_file:
            mime = ""
            mm = _MIME.search(chunk)
            if mm:
                mime = urllib.parse.unquote(mm.group(1))
            ext = os.path.splitext(title)[1].lower()
            google_export = mime in GOOGLE_EXPORT
            office = ext in OFFICE_EXTS
            printable = mime == "application/pdf" or ext == ".pdf" or google_export or office
            why = None
            if not printable:
                label = mime or ext or "unknown format"
                why = f"{label} cannot be printed from the print station"
            files.append(
                {
                    "id": entry_id,
                    "name": title,
                    "modified": modified,
                    "mime": mime,
                    "ext": ".pdf" if google_export else (ext or ".pdf"),
                    "printable": printable,
                    "why": why,
                    "convertible": google_export,
                    "office": office,
                }
            )
    return folders, files


def _listing(folder_id: str, delay: float) -> tuple[list[dict], list[dict]]:
    if delay:
        time.sleep(delay)
    body = net.fetch(LIST_URL.format(folder_id=folder_id), timeout=30, retries=2)
    return parse_listing(body.decode("utf-8", "replace"))


def crawl(config: dict, source: dict, on_progress=None) -> tuple[list[dict], list[dict], list[str]]:
    """Walk one shared folder tree for *source*.

    Returns (files, folders, errors). Paths use `` / `` separators, e.g.
    ``Fall 2026 - Common Core / Fall Week 15 / Classwork / Grade 3 / ELA``.
    """
    source_id = source["id"]
    root_id = source["folder_id"]
    label = source.get("label") or "Google Drive"
    delay = config.get("sync", {}).get("request_delay_ms", 150) / 1000.0
    max_folders = int(config.get("sync", {}).get("max_drive_folders", 1000))
    workers = 6

    seen = {root_id}
    folders = [{
        "id": f"{source_id}:{root_id}",
        "path": label,
        "parent_path": "",
        "name": label,
        "depth": 0,
        "modified": "",
    }]
    files: list[dict] = []
    errors: list[str] = []
    level: list[tuple[str, str, int]] = [(root_id, label, 0)]
    opened = 0

    while level:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(_listing, fid, delay): (fid, path, depth)
                for fid, path, depth in level
            }
            next_level: list[tuple[str, str, int]] = []
            for fut in as_completed(futures):
                fid, path, depth = futures[fut]
                opened += 1
                try:
                    subfolders, found = fut.result()
                except Exception as exc:  # noqa: BLE001 - report and continue
                    errors.append(f"{path}: {exc}")
                    continue
                for sub in subfolders:
                    if sub["id"] in seen or len(folders) >= max_folders:
                        continue
                    seen.add(sub["id"])
                    child_path = f"{path}{PATH_SEP}{sub['name']}"
                    folders.append(
                        {
                            "id": f"{source_id}:{sub['id']}",
                            "path": child_path,
                            "parent_path": path,
                            "name": sub["name"],
                            "depth": depth + 1,
                            "modified": sub["modified"],
                        }
                    )
                    next_level.append((sub["id"], child_path, depth + 1))
                for f in found:
                    files.append(
                        {
                            "id": f"{source_id}:{f['id']}",
                            "remote_id": f["id"],
                            "folder_path": path,
                            "folder_name": path.rsplit(PATH_SEP, 1)[-1],
                            "name": f["name"],
                            "ext": f["ext"],
                            "size": None,
                            "modified": f["modified"],
                            "mime": f["mime"],
                            "printable": f["printable"],
                            "why": f["why"],
                            "rel_path": f"files/{source_id}/{f['id']}{f['ext'] or '.pdf'}",
                            "meta_json": (
                                '{"convert": true}' if f.get("office")
                                else ('{"export": true}' if f.get("convertible") else None)
                            ),
                        }
                    )
                if on_progress:
                    on_progress(opened, len(folders), len(files))
            level = next_level
    return files, folders, errors


def download(row: dict, dest_path: str) -> str:
    """Download one Drive file, with a confirm-token fallback for PDFs."""
    file_id = row["remote_id"]
    mime = (row.get("mime") or "").strip()
    ext = (row.get("ext") or "").lower()
    export = GOOGLE_EXPORT.get(mime)
    expect_pdf = bool(export) or mime == "application/pdf" or ext == ".pdf"
    if export:
        data = net.fetch(export.format(file_id=file_id), timeout=120, retries=2)
    else:
        data = net.fetch(FILE_URL.format(file_id=file_id), timeout=120, retries=2)
        if expect_pdf and not data.startswith(b"%PDF"):
            data = net.fetch(FILE_URL_CONFIRM.format(file_id=file_id), timeout=120, retries=2)
    if expect_pdf and not data.startswith(b"%PDF"):
        snippet = data[:120].decode("utf-8", "replace").replace("\n", " ")
        raise ValueError(f"Google Drive did not return a PDF (got: {snippet!r})")
    if not data:
        raise ValueError("Google Drive returned an empty file")
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    tmp = dest_path + ".part"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, dest_path)
    return dest_path
