"""HTTP API + static file serving for Print Station."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import os
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__
from . import config as config_mod
from .printing import PrintError
from .sources import links as link_mod

log = logging.getLogger("printstation.web")

STATIC_TYPES = {
    "index.html": "text/html; charset=utf-8",
    "admin.html": "text/html; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
    "admin.js": "application/javascript; charset=utf-8",
    "styles.css": "text/css; charset=utf-8",
    "theme.js": "application/javascript; charset=utf-8",
    "favicon.svg": "image/svg+xml",
    "logo.svg": "image/svg+xml",
    "fonts/jost-latin.woff2": "font/woff2",
    "fonts/montserrat-latin.woff2": "font/woff2",
}

REMOTE_RE = r"([A-Za-z0-9_-]{4,})"
SOURCE_ID = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"
FILE_PATH_RE = re.compile(rf"^/api/(thumb|download|file)/({SOURCE_ID})/{REMOTE_RE}$")

MAX_BODY = 512 * 1024


class APIError(Exception):
    def __init__(self, status: int, error: str, detail: str | None = None):
        super().__init__(detail or error)
        self.status = status
        self.error = error
        self.detail = detail or error


class RateLimiter:
    def __init__(self, max_events: int, window: float):
        self.max_events = max_events
        self.window = window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if now - t < self.window]
            if len(hits) >= self.max_events:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True


class App:
    def __init__(self, cfg: dict, base: str, db, library, engine, urls: dict,
                 config_path: str | None = None):
        self.cfg = cfg
        self.base = base
        self.db = db
        self.library = library
        self.engine = engine
        self.urls = urls
        self.config_path = config_path or os.path.join(base, "config.json")
        self._config_lock = threading.Lock()
        self.static_dir = os.path.join(base, "static")
        self.print_limiter = RateLimiter(
            max_events=int(cfg["access"].get("print_per_minute", 12)), window=60
        )
        self._recent: dict[str, float] = {}
        self._recent_lock = threading.Lock()
        self.demo = False

    # ------------------------------------------------------------- helpers
    def admin_ok(self, key: str | None) -> bool:
        expected = str(self.cfg["access"].get("admin_key") or "")
        return bool(expected) and bool(key) and hmac.compare_digest(str(key), expected)

    def check_dedupe(self, client: str, payload: dict) -> None:
        window = float(self.cfg["printing"].get("dedupe_seconds", 3))
        digest = hashlib.sha1(
            (client + json.dumps(payload, sort_keys=True)).encode("utf-8")
        ).hexdigest()
        now = time.time()
        with self._recent_lock:
            previous = self._recent.get(digest)
            self._recent = {k: v for k, v in self._recent.items() if now - v < window}
            if previous and now - previous < window:
                raise APIError(429, "duplicate_request",
                               "That print request was just sent. Check the jobs panel.")
            self._recent[digest] = now

    def sync_payload(self) -> dict:
        status = self.library.status()
        known = {}
        for source in config_mod.source_list(self.cfg):
            key = source["id"]
            value = status.get(key) or {}
            known[key] = {
                "status": value.get("status") or "idle",
                "last_ok": value.get("last_ok"),
                "error": value.get("error"),
                "count": value.get("count", 0),
                "detail": value.get("detail"),
            }
        return known

    def source_summaries(self) -> list[dict]:
        """Public source metadata for the sidebar tabs."""
        return [
            {
                "id": source["id"],
                "type": source.get("type"),
                "label": source.get("label") or source["id"],
                "enabled": bool(source.get("enabled", True)),
            }
            for source in config_mod.source_list(self.cfg)
        ]

    def source_details(self) -> list[dict]:
        """Admin source metadata, including the public folder link."""
        out = []
        for source in config_mod.source_list(self.cfg):
            item = {
                "id": source["id"],
                "type": source.get("type"),
                "label": source.get("label") or source["id"],
                "enabled": bool(source.get("enabled", True)),
            }
            if source.get("type") == "drive":
                item["folder_id"] = source.get("folder_id") or ""
                item["url"] = (
                    "https://drive.google.com/drive/folders/" + str(source.get("folder_id") or "")
                )
            else:
                item["url"] = source.get("url") or ""
            out.append(item)
        return out

    def add_source(self, raw_link: str, label: str = "") -> dict:
        """Validate a pasted folder link, save it, and start indexing it."""
        with self._config_lock:
            sources = config_mod.source_list(self.cfg)
            source = link_mod.build_source(raw_link, label, sources)
            previous = self.cfg.get("sources")
            self.cfg["sources"] = [*sources, source]
            try:
                config_mod.save(self.config_path, self.cfg)
            except Exception:
                self.cfg["sources"] = previous
                raise
        # The new source has no sync state yet, so a non-forced wake syncs it
        # immediately without re-crawling folders that are already fresh.
        self.library.request_sync(force=False)
        return source

    def remove_source(self, source_id: str) -> dict:
        """Remove a folder source and everything indexed from it."""
        with self._config_lock:
            sources = config_mod.source_list(self.cfg)
            source = next((item for item in sources if item["id"] == source_id), None)
            if source is None:
                raise APIError(404, "not_found", "Folder source not found.")
            if self.library.sync_busy():
                raise APIError(
                    409, "sync_running",
                    "A library sync is running. Wait for it to finish, then remove the folder.",
                )
            previous = self.cfg.get("sources")
            self.cfg["sources"] = [item for item in sources if item["id"] != source_id]
            try:
                config_mod.save(self.config_path, self.cfg)
            except Exception:
                self.cfg["sources"] = previous
                raise
        self.library.remove_source(source_id)
        return source

    def printer_summary(self) -> dict:
        try:
            card = self.engine.printer_card()
        except Exception:  # noqa: BLE001
            card = {"name": "", "display": "No printer", "state": "missing", "is_default": False}
        return {
            "name": card.get("name") or "",
            "display": card.get("display") or "No printer",
            "state": card.get("state") or "missing",
            "is_default": bool(card.get("is_default")),
        }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = f"PrintStation/{__version__}"

    # ------------------------------------------------------------- plumbing
    @property
    def app(self) -> App:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # quieter than the default
        log.debug("%s - %s", self.address_string(), fmt % args)

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def do_HEAD(self):  # noqa: N802
        self._dispatch("GET", head=True)

    def _dispatch(self, method: str, head: bool = False) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if path in ("/", "/index.html"):
                self._static("index.html", head=head)
            elif path == "/admin":
                self._static("admin.html", head=head)
            elif path.startswith("/static/"):
                self._static(path[len("/static/"):], head=head)
            elif path.startswith("/api/"):
                if method == "POST":
                    self._api_post(path, query)
                else:
                    self._api_get(path, query, head=head)
            else:
                self._send_json({"error": "not_found", "detail": "Not found"}, 404, head=head)
        except APIError as exc:
            self._send_json({"error": exc.error, "detail": exc.detail}, exc.status, head=head)
        except PrintError as exc:
            self._send_json({"error": "print_failed", "detail": str(exc)},
                            getattr(exc, "status", 400), head=head)
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001
            log.exception("unhandled error on %s %s", method, path)
            self._send_json({"error": "server_error", "detail": str(exc)}, 500, head=head)

    # ------------------------------------------------------------- responses
    def _send_bytes(self, body: bytes, content_type: str, status: int = 200,
                    extra: dict | None = None, head: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head:
            try:
                self.wfile.write(body)
            except BrokenPipeError:
                pass

    def _send_json(self, payload, status: int = 200, head: bool = False) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status,
                         {"Cache-Control": "no-store"}, head=head)

    def _static(self, name: str, head: bool = False) -> None:
        if name not in STATIC_TYPES:
            raise APIError(404, "not_found", "No such file")
        path = os.path.join(self.app.static_dir, *name.split("/"))
        if not os.path.exists(path):
            raise APIError(404, "not_found", "Front-end is not installed")
        with open(path, "rb") as fh:
            body = fh.read()
        # Revalidate code/CSS/HTML so an updated app shows up immediately; fonts
        # and images can stay cached.
        if name.endswith((".html", ".js", ".css")):
            cache = "no-cache"
        else:
            cache = "public, max-age=86400"
        self._send_bytes(body, STATIC_TYPES[name], 200, {"Cache-Control": cache}, head=head)

    def _json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            raise APIError(413, "too_large", "Request body is too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            raise APIError(400, "bad_json", "Request body must be JSON") from None
        if not isinstance(data, dict):
            raise APIError(400, "bad_json", "Request body must be a JSON object")
        return data

    # ---------------------------------------------------------------- GET
    def _api_get(self, path: str, query: dict, head: bool = False) -> None:
        app = self.app
        if path == "/api/health":
            local_client = self.client_address[0] in ("127.0.0.1", "::1")
            payload = {
                "ok": True,
                "version": __version__,
                "brand": app.cfg.get("brand", ""),
                "subtitle": app.cfg.get("subtitle", ""),
                "printer": app.printer_summary(),
                "sync": app.sync_payload(),
                "sources": app.source_summaries(),
                "urls": app.urls,
                "admin_available": local_client,
            }
            if local_client:
                payload["admin_url"] = f"/admin?key={app.cfg['access']['admin_key']}"
            self._send_json(payload, head=head)
        elif path == "/api/printers":
            printers = app.engine.printers()
            preferred = app.engine.preferred() if printers else ""
            self._send_json({"preferred": preferred, "printers": printers}, head=head)
        elif path == "/api/library":
            source = (query.get("source") or ["all"])[0]
            folder = (query.get("folder") or [None])[0]
            q = (query.get("q") or [None])[0]
            sort = (query.get("sort") or ["recent"])[0]
            valid_sources = {item["id"] for item in config_mod.source_list(app.cfg)}
            if source != "all" and source not in valid_sources:
                source = "all"
            if sort not in ("recent", "name", "pages"):
                sort = "recent"
            try:
                data = app.library.query(source=source, folder=folder, q=q, sort=sort)
            except Exception as exc:  # noqa: BLE001
                raise APIError(500, "library_error", str(exc)) from None
            self._send_json(data, head=head)
        elif path == "/api/jobs":
            limit = 20
            try:
                limit = max(1, min(100, int((query.get("limit") or ["20"])[0])))
            except ValueError:
                pass
            self._send_json({"jobs": app.engine.jobs_payload(limit)}, head=head)
        elif path == "/api/qr.png":
            self._qr(query, head=head)
        elif path == "/api/admin/status":
            self._require_admin(query, None)
            printers = app.engine.printers(force=True)
            self._send_json(
                {
                    "ok": True,
                    "version": __version__,
                    "printers": printers,
                    "sync": app.sync_payload(),
                    "jobs": app.engine.jobs_payload(50),
                    "config": {
                        "brand": app.cfg.get("brand", ""),
                        "subtitle": app.cfg.get("subtitle", ""),
                        "port": app.cfg.get("port"),
                        "admin_key": app.cfg["access"]["admin_key"],
                        "printer": app.cfg["printer"].get("preferred"),
                        "dry_run": bool(app.engine.dry_run),
                        "urls": app.urls,
                        "sources": app.source_details(),
                    },
                },
                head=head,
            )
        else:
            match = FILE_PATH_RE.match(path)
            if match:
                kind, source, remote_id = match.groups()
                row = app.db.get_file_by_remote(source, remote_id)
                if not row:
                    raise APIError(404, "not_found", "File not found; refresh the library.")
                if kind == "thumb":
                    body = app.library.thumbnail(row)
                    if body is None:
                        raise APIError(404, "no_thumbnail", "Thumbnail unavailable")
                    self._send_bytes(body, "image/png", 200,
                                     {"Cache-Control": "public, max-age=86400"}, head=head)
                elif kind == "download":
                    try:
                        path_on_disk = app.library.ensure_pdf(row)
                    except Exception as exc:  # noqa: BLE001
                        raise APIError(409, "not_printable", str(exc)) from None
                    with open(path_on_disk, "rb") as fh:
                        body = fh.read()
                    filename = urllib.parse.quote(os.path.splitext(row["name"])[0] + ".pdf")
                    self._send_bytes(
                        body, "application/pdf", 200,
                        {"Content-Disposition": f"inline; filename*=UTF-8''{filename}",
                         "Cache-Control": "private, max-age=600"},
                        head=head,
                    )
                else:  # file meta
                    try:
                        meta = app.library.meta(row)
                    except Exception as exc:  # noqa: BLE001
                        raise APIError(409, "not_printable", str(exc)) from None
                    self._send_json(
                        {
                            "name": row["name"],
                            "pages": meta["pages"],
                            "paper": meta["paper"],
                            "size": row["size"],
                            "modified": row["modified"],
                            "printable": bool(row["printable"]),
                            "why": row["why"],
                            "download": f"/api/download/{source}/{remote_id}",
                        },
                        head=head,
                    )
                return
            raise APIError(404, "not_found", "Unknown API endpoint")

    def _qr(self, query: dict, head: bool = False) -> None:
        url = (query.get("url") or [self.app.urls["lan"]])[0]
        if not url.startswith(("http://", "https://")) or len(url) > 500:
            url = self.app.urls["lan"]
        try:
            import segno

            buf = io.BytesIO()
            segno.make(url, error="m").save(buf, kind="png", scale=6, border=2)
            self._send_bytes(buf.getvalue(), "image/png", 200,
                             {"Cache-Control": "no-store"}, head=head)
        except Exception as exc:  # noqa: BLE001
            raise APIError(500, "qr_error", str(exc)) from None

    # --------------------------------------------------------------- POST
    def _api_post(self, path: str, query: dict) -> None:
        app = self.app
        body = self._json_body()

        if path == "/api/print":
            client = self.client_address[0]
            if not app.print_limiter.allow(client):
                raise APIError(429, "rate_limited",
                               "Too many print requests. Wait a minute and try again.")
            app.check_dedupe(client, body)
            lines = body.get("lines")
            if not isinstance(lines, list) or not lines:
                raise APIError(400, "invalid_request", "Select at least one file.")
            name = str(body.get("name") or "").strip()[:60]
            printer = body.get("printer") or None
            result = app.engine.submit(lines, printer, name, client)
            self._send_json(result)

        elif path == "/api/sync":
            self._send_json({"started": app.library.request_sync()})

        elif path == "/api/merge":
            lines = body.get("lines") or []
            if not isinstance(lines, list) or not lines:
                raise APIError(400, "invalid_request", "Select at least one file.")
            if len(lines) > 50:
                raise APIError(400, "invalid_request", "Select at most 50 files to merge.")
            rows = []
            for line in lines:
                source = line.get("source")
                remote_id = line.get("remote_id")
                row = app.db.get_file_by_remote(source, remote_id) if source and remote_id else None
                if not row:
                    raise APIError(404, "not_found", "One of those files is no longer available.")
                rows.append(row)
            try:
                data = app.library.merge(rows)
            except Exception as exc:  # noqa: BLE001
                raise APIError(400, "merge_failed", f"Could not build the PDF: {exc}") from None
            self._send_bytes(data, "application/pdf", 200,
                             {"Content-Disposition": "attachment; filename=print-packet.pdf"})

        elif path == "/api/jobs/cancel":
            raise APIError(400, "invalid_request", "Use /api/jobs/<id>/cancel")

        else:
            match = re.match(r"^/api/jobs/([a-f0-9]{6,})/cancel$", path)
            if match:
                app.engine.cancel(match.group(1))
                self._send_json({"ok": True})
                return
            if path == "/api/admin/cancel":
                self._require_admin(query, body)
                job_id = str(body.get("id") or "")
                if not job_id:
                    raise APIError(400, "invalid_request", "Missing job id")
                app.engine.cancel(job_id)
                self._send_json({"ok": True})
            elif path == "/api/admin/sync":
                self._require_admin(query, body)
                self._send_json({"started": app.library.request_sync()})
            elif path == "/api/admin/sources":
                self._require_admin(query, body)
                try:
                    source = app.add_source(str(body.get("url") or ""),
                                            str(body.get("label") or ""))
                except ValueError as exc:
                    raise APIError(400, "invalid_source", str(exc)) from None
                self._send_json({"ok": True, "source": source})
            elif re.match(rf"^/api/admin/sources/({SOURCE_ID})/remove$", path):
                match = re.match(rf"^/api/admin/sources/({SOURCE_ID})/remove$", path)
                self._require_admin(query, body)
                source = app.remove_source(match.group(1))
                self._send_json({"ok": True, "removed": source.get("id")})
            elif path == "/api/admin/print-test":
                self._require_admin(query, body)
                printer = body.get("printer") or None
                try:
                    result = app.engine.test_page(printer, "Admin test")
                except PrintError as exc:
                    raise APIError(exc.status, "print_failed", str(exc)) from None
                self._send_json({"ok": True, **result})
            else:
                raise APIError(404, "not_found", "Unknown API endpoint")

    # --------------------------------------------------------------- admin
    def _require_admin(self, query: dict, body: dict | None) -> None:
        key = None
        if query.get("key"):
            key = query["key"][0]
        if not key and body:
            key = body.get("key")
        if not key:
            header = self.headers.get("X-Admin-Key")
            key = header
        if not self.app.admin_ok(key):
            raise APIError(403, "forbidden", "Invalid or missing admin key.")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    app: App
