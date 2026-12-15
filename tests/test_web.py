import json
import threading
import urllib.error
import urllib.request

from portal import config as config_mod
from portal import web


class StubLibrary:
    def __init__(self):
        self.sync_requested = 0
        self.removed = []

    def status(self):
        return {"drive": {"status": "ok", "last_ok": 100.0, "error": None, "count": 2}}

    def query(self, source="all", folder=None, q=None, sort="recent"):
        return {
            "files": [{"id": "drive:x", "name": "a.pdf", "pages": 2, "tags": ["Classwork"]}],
            "folders": [],
            "counts": {"files": 1, "pages": 2},
            "sync": self.status(),
            "total": 1,
        }

    def request_sync(self, force=True):
        self.sync_requested += 1
        return True

    def sync_busy(self):
        return False

    def remove_source(self, source_id):
        self.removed.append(source_id)

    def merge(self, rows):
        return b"%PDF-1.4 merged"

    def ensure_cached(self, row):
        raise AssertionError("not used")


class StubEngine:
    dry_run = False

    def __init__(self):
        self.cancelled = []

    def printers(self, force=False):
        return [
            {
                "name": "Kyocera_TASKalfa_MZ5001i",
                "display": "Kyocera TASKalfa MZ5001i",
                "state": "idle",
                "is_default": True,
                "capabilities": {"duplex": [{"value": "None", "label": "Single-sided", "default": True}]},
            }
        ]

    def preferred(self):
        return "Kyocera_TASKalfa_MZ5001i"

    def printer_card(self, queue=None):
        return self.printers()[0]

    def printer_summary(self):  # pragma: no cover - not used by App
        return self.printers()[0]

    def jobs_payload(self, limit=20):
        return []

    def submit(self, lines, printer, name, ip):
        return {"request_id": "t", "printer": "Q", "jobs": []}

    def cancel(self, job_id):
        self.cancelled.append(job_id)
        return True

    def poll(self):
        pass

    def test_page(self, printer=None, user_name=""):
        return {"lp_id": "Q-7", "detail": "ok"}


def start_server(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html>hi</html>")
    cfg = config_mod.new_config()
    cfg["access"]["admin_key"] = "test-key"
    app = web.App(cfg, str(tmp_path), None, StubLibrary(), StubEngine(),
                  {"local": "http://127.0.0.1:1", "lan": "http://127.0.0.1:1",
                   "bonjour": "http://x.local:1"})
    server = web.Server(("127.0.0.1", 0), web.Handler)
    server.app = app
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, app


def request(server, path, method="GET", payload=None, headers=None):
    url = f"http://127.0.0.1:{server.server_address[1]}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def test_health(tmp_path):
    server, _app = start_server(tmp_path)
    try:
        status, body = request(server, "/api/health")
        assert status == 200
        data = json.loads(body)
        assert data["ok"] is True
        assert data["printer"]["name"] == "Kyocera_TASKalfa_MZ5001i"
        assert data["sync"]["drive"]["status"] == "ok"
    finally:
        server.shutdown()


def test_library_and_index(tmp_path):
    server, _app = start_server(tmp_path)
    try:
        status, body = request(server, "/api/library?source=all")
        assert status == 200
        assert json.loads(body)["files"][0]["name"] == "a.pdf"
        status, body = request(server, "/")
        assert status == 200
        assert b"hi" in body
    finally:
        server.shutdown()


def test_admin_key_required(tmp_path):
    server, app = start_server(tmp_path)
    try:
        status, _ = request(server, "/api/admin/status")
        assert status == 403
        status, body = request(server, "/api/admin/status?key=test-key")
        assert status == 200
        assert json.loads(body)["config"]["admin_key"] == "test-key"
    finally:
        server.shutdown()


def test_unknown_api_404(tmp_path):
    server, _app = start_server(tmp_path)
    try:
        status, body = request(server, "/api/nope")
        assert status == 404
        assert json.loads(body)["error"] == "not_found"
    finally:
        server.shutdown()


def test_print_requires_lines(tmp_path):
    server, _app = start_server(tmp_path)
    try:
        status, body = request(server, "/api/print", "POST", {"lines": []})
        assert status == 400
        assert "Select at least one file" in json.loads(body)["detail"]
    finally:
        server.shutdown()


def test_cancel_route(tmp_path):
    server, app = start_server(tmp_path)
    try:
        status, _ = request(server, "/api/jobs/abcdef12/cancel", "POST", {})
        assert status == 200
        assert app.engine.cancelled == ["abcdef12"]
    finally:
        server.shutdown()


def test_sync_route(tmp_path):
    server, app = start_server(tmp_path)
    try:
        status, _ = request(server, "/api/sync", "POST", {})
        assert status == 200
        assert app.library.sync_requested == 1
    finally:
        server.shutdown()


def test_health_lists_folder_sources(tmp_path):
    server, _app = start_server(tmp_path)
    try:
        status, body = request(server, "/api/health")
        assert status == 200
        data = json.loads(body)
        assert [source["id"] for source in data["sources"]] == ["drive", "dropbox"]
        assert data["sources"][0]["label"] == "Fall 2026 - Common Core"
    finally:
        server.shutdown()


def test_admin_add_and_remove_source(tmp_path):
    server, app = start_server(tmp_path)
    try:
        link = "https://www.dropbox.com/scl/fo/newfolder/newkey?dl=0&rlkey=newrlkey"
        status, body = request(
            server, "/api/admin/sources", "POST",
            {"key": "test-key", "url": link, "label": "Regents Prep"},
        )
        assert status == 200
        data = json.loads(body)
        source = data["source"]
        assert source["type"] == "dropbox"
        assert source["label"] == "Regents Prep"
        assert source["url"].startswith("https://www.dropbox.com/scl/fo/newfolder/newkey")
        assert app.library.sync_requested == 1
        saved = config_mod.load(str(tmp_path / "config.json"))
        assert any(item["id"] == source["id"] for item in saved["sources"])
        status, body = request(server, "/api/health")
        ids = [item["id"] for item in json.loads(body)["sources"]]
        assert source["id"] in ids

        status, body = request(
            server, f"/api/admin/sources/{source['id']}/remove", "POST",
            {"key": "test-key"},
        )
        assert status == 200
        assert json.loads(body)["removed"] == source["id"]
        assert app.library.removed == [source["id"]]
        saved = config_mod.load(str(tmp_path / "config.json"))
        assert all(item["id"] != source["id"] for item in saved["sources"])
    finally:
        server.shutdown()


def test_admin_add_source_rejects_bad_or_duplicate_link(tmp_path):
    server, _app = start_server(tmp_path)
    try:
        status, body = request(
            server, "/api/admin/sources", "POST",
            {"key": "test-key", "url": "https://drive.google.com/file/d/abc/view"},
        )
        assert status == 400
        assert "file link" in json.loads(body)["detail"]
        existing = config_mod.new_config()["sources"][0]["folder_id"]
        status, body = request(
            server, "/api/admin/sources", "POST",
            {"key": "test-key", "url": f"https://drive.google.com/drive/folders/{existing}"},
        )
        assert status == 400
        assert "already added" in json.loads(body)["detail"]
    finally:
        server.shutdown()
