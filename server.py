#!/usr/bin/env python3
"""Tanjim's Khan's Print Station - a LAN print portal for course material.

Run:  python3 server.py  [--port 8080] [--local] [--dry-run]
"""

from __future__ import annotations

import argparse
import errno
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from portal import __version__
from portal import config as config_mod
from portal.db import DB
from portal.library import Library
from portal.printing import PrintEngine
from portal.web import App, Handler, Server

log = logging.getLogger("printstation")


def local_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.5)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except OSError:
        return "127.0.0.1"


def bonjour_host() -> str:
    try:
        name = subprocess.run(
            ["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=3
        ).stdout.strip()
        if name:
            return name.lower() + ".local"
    except (OSError, subprocess.SubprocessError):
        pass
    return socket.gethostname().split(".")[0].lower() + ".local"


class QuietServer(Server):
    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError)):
            log.debug("client disconnected: %s", client_address)
            return
        super().handle_error(request, client_address)


def build_urls(host: str, port: int) -> dict:
    if host not in ("0.0.0.0", "::", ""):
        base = f"http://{host}:{port}"
        return {"local": base, "lan": base, "bonjour": base}
    ip = local_ip()
    return {
        "local": f"http://127.0.0.1:{port}",
        "lan": f"http://{ip}:{port}",
        "bonjour": f"http://{bonjour_host()}:{port}",
    }


def already_running(port: int) -> str | None:
    """Return the running Print Station version if one is on this port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as resp:
            data = json.load(resp)
        if data.get("ok") and data.get("version"):
            return str(data["version"])
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        pass
    return None


def make_server(app: App, host: str, port: int) -> Server:
    last_error: OSError | None = None
    for candidate in range(port, port + 12):
        try:
            server = QuietServer((host, candidate), Handler)
            server.app = app
            app.cfg["port"] = candidate
            app.urls = build_urls(host, candidate)
            return server
        except OSError as exc:
            last_error = exc
            if exc.errno == errno.EADDRINUSE:
                running = already_running(candidate)
                if running:
                    raise SystemExit(
                        f"Print Station {running} is already running on port {candidate}. "
                        "Open http://127.0.0.1:%d instead of starting another copy." % candidate
                    ) from None
                continue
            if exc.errno == errno.EACCES:
                continue
            raise
    raise SystemExit(f"Could not bind a port ({last_error})")


def banner(app: App, server: Server) -> None:
    urls = app.urls
    card = app.printer_summary()
    key = app.cfg["access"]["admin_key"]
    lines = [
        "",
        f"  {app.cfg.get('brand', 'Print Station')} {__version__}",
        f"  ------------------------------------------------------------",
        f"  Local:    {urls['local']}",
        f"  Branch:   {urls['lan']}",
        f"  Bonjour:  {urls['bonjour']}",
        f"  Printer:  {card['display']} ({card['state']})",
        f"  Admin:    {urls['local']}/admin?key={key}",
        f"  Data:     {os.path.join(str(ROOT), app.cfg['paths']['data'])}",
        "  ------------------------------------------------------------",
        "  Keep this window open while printing. Ctrl-C to stop.",
        "",
    ]
    for line in lines:
        print(line)
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print Station")
    parser.add_argument("--config", default=str(ROOT / "config.json"))
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--local", action="store_true", help="bind to 127.0.0.1 only")
    parser.add_argument("--dry-run", action="store_true", help="never touch CUPS")
    parser.add_argument("--sync-only", action="store_true", help="refresh the library and exit")
    parser.add_argument("--no-sync", action="store_true", help="serve without background sync")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )

    cfg = config_mod.load(args.config)
    if args.host:
        cfg["host"] = args.host
    if args.port:
        cfg["port"] = args.port
    if args.local:
        cfg["host"] = "127.0.0.1"

    base = str(ROOT)
    os.makedirs(config_mod.cache_dir(cfg, base), exist_ok=True)
    db = DB(os.path.join(config_mod.data_dir(cfg, base), "library.db"))
    library = Library(cfg, db, base)
    engine = PrintEngine(cfg, db, base, library, dry_run=args.dry_run)
    app = App(cfg, base, db, library, engine, build_urls(cfg["host"], cfg["port"] or 8080),
              config_path=args.config)

    if args.sync_only:
        print("Refreshing the library...")
        result = library.sync_all(force=True)
        print(result)
        return 0

    if not args.no_sync:
        library.start()

    if not args.dry_run:
        def poll_forever():
            while True:
                time.sleep(4)
                try:
                    engine.poll()
                except Exception:  # noqa: BLE001
                    log.exception("job poll failed")

        threading.Thread(target=poll_forever, name="jobs", daemon=True).start()

    server = make_server(app, cfg["host"], int(cfg["port"] or 8080))
    app.cfg["port"] = server.server_address[1]
    app.urls = build_urls(cfg["host"], app.cfg["port"])

    # Simple start/stop scripts use these two files.
    pid_path = os.path.join(config_mod.data_dir(cfg, base), "server.pid")
    url_path = os.path.join(config_mod.data_dir(cfg, base), "url.txt")
    try:
        os.makedirs(os.path.dirname(pid_path), exist_ok=True)
        with open(pid_path, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
        with open(url_path, "w", encoding="utf-8") as fh:
            fh.write(app.urls["local"] + "\n")
    except OSError as exc:
        log.warning("could not write pid/url files: %s", exc)

    def _terminate(signum, frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _terminate)

    banner(app, server)

    try:
        server.serve_forever(poll_interval=0.4)
    except (KeyboardInterrupt, SystemExit):
        print("\nStopping...")
    finally:
        library.stop()
        server.server_close()
        try:
            os.remove(pid_path)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
