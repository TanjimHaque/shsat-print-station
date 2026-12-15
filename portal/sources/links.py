"""Parse and validate Google Drive and Dropbox folder share links.

The admin page accepts a pasted folder link and turns it into a source record.
Only public share links for the two supported providers are accepted; the
adapters themselves remain in ``drive.py`` and ``dropbox.py``.
"""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

_DRIVE_ID = re.compile(r"^[A-Za-z0-9_-]{10,}$")
_DRIVE_FOLDER_PATH = re.compile(r"^/drive/(?:u/\d+/)?folders/([A-Za-z0-9_-]{10,})")
_DROPBOX_FOLDER_PATH = re.compile(r"^/(?:scl/fo/|sh/)")


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _normalise_dropbox_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
             if key != "dl"]
    return urlunsplit(
        ("https", "www.dropbox.com", (parts.path or "").rstrip("/"), urlencode(query), "")
    )


def parse_folder_link(raw: str) -> dict:
    """Return ``{type: "drive", folder_id}`` or ``{type: "dropbox", url}``.

    Raises ``ValueError`` with a user-facing message when the link is not a
    supported shared folder.
    """
    text = str(raw or "").strip()
    if not text:
        raise ValueError("Paste a Google Drive or Dropbox folder link.")
    if len(text) > 2000:
        raise ValueError("That folder link is too long.")
    # A bare Google Drive folder id is convenient too.
    if "/" not in text and " " not in text and _DRIVE_ID.match(text):
        return {"type": "drive", "folder_id": text}

    candidate = text if "://" in text else "https://" + text
    parts = urlsplit(candidate)
    if parts.scheme not in ("http", "https"):
        raise ValueError("Paste a full folder link starting with https://.")
    host = (parts.hostname or "").lower()
    path = parts.path or ""

    if _host_matches(host, "drive.google.com"):
        match = _DRIVE_FOLDER_PATH.match(path)
        if match:
            return {"type": "drive", "folder_id": match.group(1)}
        if path.rstrip("/") in ("/open", "/folderview"):
            folder_id = (parse_qs(parts.query).get("id") or [""])[0].strip()
            if _DRIVE_ID.match(folder_id):
                return {"type": "drive", "folder_id": folder_id}
        if re.search(r"/(?:file|document|spreadsheets|presentation|drawings)/d/", path):
            raise ValueError(
                "That is a Google Drive file link. Open the folder, click Share, "
                "and paste the folder link instead."
            )
        raise ValueError(
            "That Google Drive link does not look like a folder link. Open the folder "
            "and use Share → Copy link."
        )

    if _host_matches(host, "dropbox.com"):
        if path.startswith("/scl/fi/") or (path.startswith("/s/") and not path.startswith("/sh/")):
            raise ValueError(
                "That is a Dropbox file link. Open the folder, use Share → Copy link, "
                "and paste the folder link instead."
            )
        if _DROPBOX_FOLDER_PATH.match(path):
            return {"type": "dropbox", "url": _normalise_dropbox_url(candidate)}
        raise ValueError(
            "That Dropbox link does not look like a shared folder. Open the folder, "
            "use Share → Copy link, and paste that link."
        )

    raise ValueError(
        "Unsupported link. Paste a Google Drive folder link or a Dropbox shared-folder link."
    )


def canonical_key(source: dict) -> str:
    """Stable identity for duplicate detection, ignoring Dropbox ``dl`` flags."""
    if source.get("type") == "drive":
        return "drive:" + str(source.get("folder_id") or "").strip()
    return "dropbox:" + _normalise_dropbox_url(str(source.get("url") or ""))


def _default_label(source_type: str, existing: list[dict]) -> str:
    base = "Google Drive" if source_type == "drive" else "Dropbox"
    same_type = [source for source in existing if source.get("type") == source_type]
    if not same_type:
        return base
    used = {str(source.get("label") or "") for source in existing}
    number = len(same_type) + 1
    while f"{base} {number}" in used:
        number += 1
    return f"{base} {number}"


def build_source(raw: str, label: str, existing: list[dict]) -> dict:
    """Build a new source record from a pasted link and optional display name."""
    parsed = parse_folder_link(raw)
    key = canonical_key(parsed)
    for source in existing or []:
        if canonical_key(source) == key:
            name = source.get("label") or source.get("id") or "another folder"
            raise ValueError(f"That folder is already added as “{name}”.")
    clean_label = re.sub(r"\s+", " ", str(label or "")).strip()[:60]
    if not clean_label:
        clean_label = _default_label(parsed["type"], existing or [])
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
    base_id = f"{parsed['type']}-{digest}"
    used_ids = {str(source.get("id")) for source in (existing or [])}
    source_id = base_id
    suffix = 1
    while source_id in used_ids:
        suffix += 1
        source_id = f"{base_id}-{suffix}"
    source = {
        "id": source_id,
        "type": parsed["type"],
        "enabled": True,
        "label": clean_label,
    }
    if parsed["type"] == "drive":
        source["folder_id"] = parsed["folder_id"]
    else:
        source["url"] = parsed["url"]
    return source
