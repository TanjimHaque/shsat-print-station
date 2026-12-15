"""Library: sync orchestration, lookup, metadata, thumbnails and merging."""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from . import config as config_mod
from . import convert
from .sources import drive as drive_source
from .sources import dropbox as dropbox_source
from .sources.drive import PATH_SEP

log = logging.getLogger("printstation.library")

PAPERS = [
    ("Letter", 612, 792),
    ("Legal", 612, 1008),
    ("Tabloid", 792, 1224),
    ("A4", 595, 842),
    ("A3", 842, 1191),
    ("Statement", 396, 612),
]


def _paper_from_box(width: float, height: float) -> str:
    if width > height:
        width, height = height, width
    best, best_delta = "Letter", 1e9
    for name, w, h in PAPERS:
        delta = abs(width - w) + abs(height - h)
        if delta < best_delta:
            best, best_delta = name, delta
    return best if best_delta < 40 else "Letter"


class Library:
    def __init__(self, cfg: dict, db, base_dir: str):
        self.cfg = cfg
        self.db = db
        self.base = base_dir
        self.cache = config_mod.cache_dir(cfg, base_dir)
        self._sync_lock = threading.Lock()
        self._force = threading.Event()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._locks: dict[str, threading.Lock] = {}
        self._locks_lock = threading.Lock()
        self.dropbox_roots: dict[str, str] = {}
        self._load_dropbox_roots()

    # --------------------------------------------------------------- sources
    def sources(self) -> list[dict]:
        return config_mod.source_list(self.cfg)

    def source(self, source_id: str) -> dict | None:
        return config_mod.source_by_id(self.cfg, source_id)

    def source_type(self, source_id: str) -> str:
        source = self.source(source_id)
        if source and source.get("type"):
            return str(source["type"])
        return "dropbox" if source_id == "dropbox" else "drive"

    def source_label(self, source_id: str) -> str:
        source = self.source(source_id) or {}
        if source.get("label"):
            return str(source["label"])
        return "Dropbox" if self.source_type(source_id) == "dropbox" else "Google Drive"

    def _load_dropbox_roots(self) -> None:
        """Map each Dropbox source to its extracted folder.

        Older single-source installs stored one ``dropbox_root`` setting; it is
        adopted for the original ``dropbox`` source until the next sync.
        """
        legacy = self.db.get_setting("dropbox_root")
        roots: dict[str, str] = {}
        for source in self.sources():
            if source.get("type") != "dropbox":
                continue
            source_id = source["id"]
            root = self.db.get_setting("dropbox_root:" + source_id)
            if not root and source_id == "dropbox" and legacy:
                root = legacy
            if root:
                roots[source_id] = root
        self.dropbox_roots = roots

    # --------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self.cleanup_cache()
        self._thread = threading.Thread(target=self._loop, name="sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def request_sync(self, force: bool = True) -> bool:
        # Always leave the request pending so a source added while another sync
        # is running is picked up as soon as that sync finishes.
        if force:
            self._force.set()
        self._wake.set()
        return not self._sync_lock.locked()

    def sync_busy(self) -> bool:
        return self._sync_lock.locked()

    def _needs_sync(self) -> bool:
        ttl = float(self.cfg.get("sync", {}).get("ttl_minutes", 360)) * 60
        for source in self.sources():
            if not source.get("enabled", True):
                continue
            if not self.db.synced_recently(source["id"], ttl):
                return True
        return False

    def _loop(self) -> None:
        while not self._stop.is_set():
            manual = self._force.is_set()
            self._force.clear()
            try:
                if manual or self._needs_sync():
                    self.sync_all(force=manual)
            except Exception:  # noqa: BLE001
                log.exception("sync loop error")
            self._wake.wait(45)
            self._wake.clear()

    # ------------------------------------------------------------------- sync
    def sync_all(self, force: bool = False) -> dict:
        if not self._sync_lock.acquire(blocking=False):
            return {"started": False, "reason": "sync already running"}
        try:
            result = {}
            for source in self.sources():
                if not source.get("enabled", True):
                    continue
                source_id = source["id"]
                source_type = source.get("type")
                if source_type == "drive":
                    result[source_id] = self._sync_drive(source, force)
                elif source_type == "dropbox":
                    result[source_id] = self._sync_dropbox(source, force)
                else:
                    message = f"Unsupported source type: {source_type or 'unknown'}"
                    self.db.set_sync(source_id, "error", error=message)
                    result[source_id] = {"error": message}
            self._cleanup_dropbox_layout()
            return result
        finally:
            self._sync_lock.release()

    def _sync_drive(self, source: dict, force: bool) -> dict:
        source_id = source["id"]
        if not force and self.db.synced_recently(source_id, self.cfg["sync"]["ttl_minutes"] * 60):
            return {"skipped": True}
        log.info("drive sync [%s]: crawling shared folder", source_id)
        self.db.set_sync(source_id, "syncing", started=True, detail="crawling folders")
        last = {"opened": 0, "folders": 0, "files": 0}

        def progress(opened, folders, files):
            last.update(opened=opened, folders=folders, files=files)
            if opened % 40 == 0:
                self.db.set_sync(source_id, "syncing",
                                 detail=f"{opened} folders scanned, {files} files found")

        try:
            files, folders, errors = drive_source.crawl(self.cfg, source, on_progress=progress)
            if not files and errors:
                raise RuntimeError("; ".join(errors[:3]))
            self.db.replace_source(source_id, files, folders)
            detail = f"{len(files)} files in {len(folders)} folders"
            if errors:
                detail += f" ({len(errors)} folder errors)"
            self.db.set_sync(source_id, "ok", detail=detail)
            log.info("drive sync [%s] ok: %s", source_id, detail)
            return {"files": len(files), "folders": len(folders), "errors": errors}
        except Exception as exc:  # noqa: BLE001
            log.exception("drive sync [%s] failed", source_id)
            self.db.set_sync(source_id, "error", error=str(exc))
            return {"error": str(exc)}

    def _sync_dropbox(self, source: dict, force: bool) -> dict:
        source_id = source["id"]
        if not force and self.db.synced_recently(source_id, self.cfg["sync"]["ttl_minutes"] * 60):
            return {"skipped": True}
        log.info("dropbox sync [%s]: downloading shared folder", source_id)
        self.db.set_sync(source_id, "syncing", started=True, detail="downloading folder zip")
        try:
            result = dropbox_source.sync(self.cfg, self.cache, source)
            files = result["files"]
            folders = dropbox_source.build_folders(files, result["label"], source_id)
            self.db.replace_source(source_id, files, folders)
            root_rel = os.path.relpath(result["root"], self.base)
            self.db.set_setting("dropbox_root:" + source_id, root_rel)
            if source_id == "dropbox":
                # Keep the old single-source setting pointing at the current copy.
                self.db.set_setting("dropbox_root", root_rel)
            self.dropbox_roots[source_id] = root_rel
            dropbox_source.cleanup_roots(self.cache, source_id, result["root"])
            self.db.set_sync(source_id, "ok", detail=f"{len(files)} files")
            log.info("dropbox sync [%s] ok: %d files", source_id, len(files))
            return {"files": len(files)}
        except Exception as exc:  # noqa: BLE001
            log.exception("dropbox sync [%s] failed", source_id)
            self.db.set_sync(source_id, "error", error=str(exc))
            return {"error": str(exc)}

    def cleanup_cache(self) -> None:
        """Keep the downloaded-file and thumbnail caches under their caps.

        Oldest files are evicted first; the library index is untouched and any
        evicted PDF is simply re-downloaded the next time it is needed.
        """
        cache_cfg = self.cfg.get("cache", {}) or {}
        self._evict(os.path.join(self.cache, "files"), float(cache_cfg.get("max_files_mb", 3000)))
        self._evict(os.path.join(self.cache, "converted"), float(cache_cfg.get("max_files_mb", 3000)))
        self._evict(os.path.join(self.cache, "thumbs"), float(cache_cfg.get("max_thumbs_mb", 500)))
        cutoff = time.time() - 3600
        for root, _dirs, names in os.walk(self.cache):
            for name in names:
                if not name.endswith(".part"):
                    continue
                path = os.path.join(root, name)
                try:
                    if os.path.getmtime(path) < cutoff:
                        os.remove(path)
                except OSError:
                    pass

    @staticmethod
    def _evict(directory: str, max_mb: float) -> None:
        if max_mb <= 0 or not os.path.isdir(directory):
            return
        limit = max_mb * 1024 * 1024
        entries = []
        total = 0
        for root, _dirs, names in os.walk(directory):
            for name in names:
                path = os.path.join(root, name)
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                entries.append((stat.st_mtime, stat.st_size, path))
                total += stat.st_size
        if total <= limit:
            return
        entries.sort()
        target = limit * 0.8
        for _mtime, size, path in entries:
            if total <= target:
                break
            try:
                os.remove(path)
                total -= size
            except OSError:
                pass

    def _cleanup_dropbox_layout(self) -> None:
        """Drop pre-multi-source extracted folders that are no longer used."""
        base = os.path.join(self.cache, "dropbox")
        if not os.path.isdir(base):
            return
        source_ids = {source["id"] for source in self.sources()
                      if source.get("type") == "dropbox"}
        protected = {
            os.path.abspath(os.path.join(self.base, root))
            for root in self.dropbox_roots.values() if root
        }
        try:
            entries = os.listdir(base)
        except OSError:
            return
        for entry in entries:
            if entry.startswith(".") or entry in source_ids:
                continue
            full = os.path.abspath(os.path.join(base, entry))
            if any(path == full or path.startswith(full + os.sep) for path in protected):
                continue
            if os.path.isdir(full):
                shutil.rmtree(full, ignore_errors=True)
            else:
                try:
                    os.remove(full)
                except OSError:
                    pass

    def remove_source(self, source_id: str) -> None:
        """Forget one source: rows, sync state, thumbnails and cached copies."""
        rows = self.db.all_files([source_id]) if source_id else []
        for row in rows:
            self._remove_artifacts(row)
        self.db.delete_source(source_id)
        root = self.dropbox_roots.pop(source_id, None)
        if root:
            full = os.path.abspath(os.path.join(self.base, root))
            cache_abs = os.path.abspath(self.cache)
            if full.startswith(cache_abs + os.sep):
                shutil.rmtree(full, ignore_errors=True)
        shutil.rmtree(os.path.join(self.cache, "files", source_id), ignore_errors=True)
        if source_id == "dropbox":
            self.db.delete_setting("dropbox_root")
        self.db.delete_setting("dropbox_root:" + source_id)
        self._cleanup_dropbox_layout()

    def _remove_artifacts(self, row: dict) -> None:
        row_id = str(row.get("id") or "")
        if not row_id:
            return
        thumb = hashlib.sha1(row_id.encode("utf-8")).hexdigest()
        converted = hashlib.sha1(("pdf:" + row_id).encode("utf-8")).hexdigest()
        for path in (
            os.path.join(self.cache, "thumbs", thumb + ".png"),
            os.path.join(self.cache, "converted", converted + ".pdf"),
        ):
            try:
                os.remove(path)
            except OSError:
                pass

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        known = {source["id"] for source in self.sources()}
        return {
            key: value for key, value in self.db.sync_status().items() if key in known
        }

    def query(self, source: str = "all", folder: str | None = None,
              q: str | None = None, sort: str = "recent") -> dict:
        configured = [item["id"] for item in self.sources()]
        if source in configured:
            sources = [source]
        else:
            sources = configured
        files = self.db.all_files(sources) if sources else []
        all_for_counts = files

        if folder:
            prefix = folder + PATH_SEP
            files = [f for f in files if f["folder_path"] == folder or f["folder_path"].startswith(prefix)]
        if q:
            needle = q.strip().lower()
            files = [
                f for f in files
                if needle in (f["name"] or "").lower() or needle in (f["folder_path"] or "").lower()
            ]

        if sort == "name":
            files.sort(key=lambda f: (f["name"] or "").lower())
        elif sort == "pages":
            files.sort(key=lambda f: f["pages"] or 0, reverse=True)
        else:
            files.sort(key=lambda f: (f["modified"] or "", (f["name"] or "").lower()), reverse=True)

        source_set = set(sources)
        folder_list = [d for d in self.db.all_folders() if d["source"] in source_set]
        counts: dict[str, int] = {}
        for f in all_for_counts:
            counts[f["folder_path"]] = counts.get(f["folder_path"], 0) + 1
        folders = []
        for d in folder_list:
            path = d["path"]
            total = sum(
                n for p, n in counts.items()
                if p == path or p.startswith(path + PATH_SEP)
            )
            folders.append(
                {
                    "id": d["id"],
                    "source": d["source"],
                    "path": path,
                    "parent_path": d["parent_path"],
                    "name": d["name"],
                    "depth": d["depth"],
                    "file_count": total,
                }
            )

        labels = {}
        for item in self.sources():
            labels[item["id"]] = item.get("label") or (
                "Google Drive" if item.get("type") == "drive" else "Dropbox"
            )
        out_files = []
        converter = self.conversion_available()
        for f in files:
            src = f["source"]
            needs_conversion = self._needs_conversion(f)
            printable = bool(f["printable"])
            why = f["why"]
            if needs_conversion and not converter:
                printable = False
                why = "Word/Office file - install LibreOffice to print it"
            elif needs_conversion:
                why = None
            label = labels.get(src) or src
            out_files.append(
                {
                    "id": f["id"],
                    "source": src,
                    "remote_id": f["remote_id"],
                    "name": f["name"],
                    "folder_path": f["folder_path"],
                    "folder_name": f["folder_name"],
                    "source_label": label,
                    "printable": printable,
                    "why": why,
                    "pages": f["pages"],
                    "size": f["size"],
                    "modified": f["modified"],
                    "mime": f["mime"],
                    "tags": self.tags(f["name"], f["folder_path"]),
                    "thumb": f"/api/thumb/{src}/{f['remote_id']}",
                    "download": f"/api/download/{src}/{f['remote_id']}",
                }
            )
        pages = sum(f["pages"] or 0 for f in files)
        return {
            "files": out_files,
            "folders": folders,
            "counts": {"files": len(files), "pages": pages},
            "sync": self.status(),
            "total": len(files),
        }

    @staticmethod
    def tags(name: str, folder_path: str) -> list[str]:
        tags: list[str] = []
        text = f"{folder_path} {name}"
        upper = name.upper()
        if re.search(r"\bclasswork\b", text, re.I) or re.search(r"(^|[^A-Z])CW([^A-Z]|$)", upper):
            tags.append("Classwork")
        if re.search(r"\bhomework\b", text, re.I) or re.search(r"(^|[^A-Z])HW([^A-Z]|$)", upper):
            tags.append("Homework")
        if re.search(r"\bworkshop\b", text, re.I) or re.search(r"(^|[^A-Z])WS([^A-Z]|$)", upper):
            tags.append("Workshop")
        if re.search(r"answer|\bAK\b", text, re.I):
            tags.append("Answers")
        if re.search(r"\bpast\b", folder_path, re.I):
            tags.append("Past")
        grade = re.search(r"grade\s*(\d+)", text, re.I) or re.search(r"(\d)(?:st|nd|rd|th)\s*gr", text, re.I)
        if grade:
            tags.append(f"Grade {grade.group(1)}")
        week = re.search(r"week\s*(\d+)", text, re.I)
        if week:
            tags.append(f"Week {week.group(1)}")
        for subject in ("ELA", "Math", "Writing"):
            if re.search(rf"\b{subject}\b", text, re.I):
                tags.append(subject)
        seen: set[str] = set()
        ordered = [t for t in tags if not (t in seen or seen.add(t))]
        return ordered[:6]

    # ------------------------------------------------------------- file access
    def _abs_path(self, row: dict) -> str:
        source_id = row["source"]
        if self.source_type(source_id) == "dropbox":
            root = self.dropbox_roots.get(source_id)
            if not root:
                raise RuntimeError(
                    "That Dropbox folder has not been downloaded yet; refresh the library."
                )
            return os.path.join(self.base, root, row["rel_path"])
        return os.path.join(self.cache, row["rel_path"])

    def _lock_for(self, key: str) -> threading.Lock:
        with self._locks_lock:
            return self._locks.setdefault(key, threading.Lock())

    def ensure_cached(self, row: dict) -> str:
        path = self._abs_path(row)
        if os.path.exists(path) and os.path.getsize(path) > 0:
            return path
        if self.source_type(row["source"]) != "drive":
            raise RuntimeError("That file is missing from the downloaded copy; refresh the library.")
        with self._lock_for(row["id"]):
            if os.path.exists(path) and os.path.getsize(path) > 0:
                return path
            drive_source.download(row, path)
            self.db.update_file_meta(row["id"], row.get("pages"))
        return path

    @staticmethod
    def _needs_conversion(row: dict) -> bool:
        ext = (row.get("ext") or "").lower()
        mime = (row.get("mime") or "").lower()
        return ext in convert.OFFICE_EXTS and mime != "application/pdf"

    def conversion_available(self) -> bool:
        return convert.conversion_available()

    def ensure_pdf(self, row: dict) -> str:
        """Return a PDF path for the row, converting Office files on demand."""
        if not self._needs_conversion(row):
            return self.ensure_cached(row)
        digest = hashlib.sha1(("pdf:" + row["id"]).encode("utf-8")).hexdigest()
        out = os.path.join(self.cache, "converted", digest + ".pdf")
        if os.path.exists(out) and os.path.getsize(out) > 0:
            return out
        with self._lock_for("convert:" + row["id"]):
            if os.path.exists(out) and os.path.getsize(out) > 0:
                return out
            src = self.ensure_cached(row)
            convert.convert_to_pdf(src, out)
            self.db.update_file_meta(row["id"], row.get("pages"))
        return out

    def meta(self, row: dict) -> dict:
        path = self.ensure_pdf(row)
        pages = row.get("pages")
        paper = "Letter"
        try:
            from pypdf import PdfReader

            reader = PdfReader(path, strict=False)
            if reader.is_encrypted:
                try:
                    reader.decrypt("")
                except Exception:  # noqa: BLE001
                    raise ValueError("PDF is password protected")
            pages = len(reader.pages)
            if pages:
                box = reader.pages[0].mediabox
                paper = _paper_from_box(float(box.width), float(box.height))
            self.db.update_file_meta(row["id"], pages)
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("cannot read PDF %s: %s", row["name"], exc)
        return {"pages": pages or 0, "paper": paper, "path": path}

    def thumbnail(self, row: dict) -> bytes | None:
        digest = hashlib.sha1(row["id"].encode("utf-8")).hexdigest()
        out = os.path.join(self.cache, "thumbs", digest + ".png")
        if os.path.exists(out):
            with open(out, "rb") as fh:
                return fh.read()
        with self._lock_for("thumb:" + row["id"]):
            if os.path.exists(out):
                with open(out, "rb") as fh:
                    return fh.read()
            try:
                path = self.ensure_cached(row)
            except Exception:  # noqa: BLE001
                return None
            tmpdir = tempfile.mkdtemp(prefix="ps-thumb-")
            try:
                subprocess.run(
                    ["qlmanage", "-t", "-s", "600", "-o", tmpdir, path],
                    capture_output=True, timeout=25, check=False,
                )
                produced = [os.path.join(tmpdir, n) for n in os.listdir(tmpdir) if n.endswith(".png")]
                if not produced:
                    return None
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(produced[0], "rb") as src, open(out + ".part", "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.replace(out + ".part", out)
                with open(out, "rb") as fh:
                    return fh.read()
            except Exception as exc:  # noqa: BLE001
                log.warning("thumbnail failed for %s: %s", row["name"], exc)
                return None
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)

    def merge(self, rows: list[dict]) -> bytes:
        from pypdf import PdfWriter

        writer = PdfWriter()
        for row in rows:
            path = self.ensure_pdf(row)
            writer.append(path)
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue()
