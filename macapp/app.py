"""Tanjim's Khan's Print Station — macOS app launcher.

A small window sits next to the print station website. Closing the window (or
pressing Quit) stops the server and deletes the PDFs that were downloaded for
printing that day, keeping the library index, thumbnails and settings.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

APP_NAME = "Tanjim's Khan's Print Station"
APP_SUPPORT = Path.home() / "Library" / "Application Support" / APP_NAME
CONFIG_PATH = APP_SUPPORT / "config.json"
DATA_DIR = APP_SUPPORT / "data"
CACHE_DIR = APP_SUPPORT / "cache"
RUNTIME_PATH = APP_SUPPORT / "runtime.json"

# Finder launches apps with a minimal PATH; make sure CUPS and scutil are found.
os.environ["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin:" + os.environ.get("PATH", "")

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from portal import __version__  # noqa: E402
from portal import config as config_mod  # noqa: E402
from portal.db import DB  # noqa: E402
from portal.library import Library  # noqa: E402
from portal.printing import PrintEngine  # noqa: E402
from portal.web import App  # noqa: E402
import server as server_mod  # noqa: E402

BG = "#f9faff"
CARD = "#ffffff"
INK = "#0c2d6b"
INK_SOFT = "#2151a1"
SKY = "#58a8dc"
MUTED = "#5f7190"
BORDER = "#dfe8f3"
OK = "#1f7a4d"
WARN = "#b7791f"
ERR = "#c53030"


def resource_root() -> Path:
    """Directory that contains static/ (repo root when running from source)."""
    candidates = []
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            candidates.append(Path(sys._MEIPASS))
        exe = Path(sys.executable).resolve()
        candidates.extend([
            exe.parent,
            exe.parent.parent / "Resources",
            exe.parent.parent,
            Path.cwd(),
        ])
    else:
        candidates.append(Path(__file__).resolve().parent.parent)
    for candidate in candidates:
        try:
            if (candidate / "static" / "styles.css").is_file():
                return candidate
        except OSError:
            pass
    raise RuntimeError("Could not find the Print Station front-end assets.")


def ensure_dirs() -> None:
    APP_SUPPORT.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict:
    ensure_dirs()
    if not CONFIG_PATH.exists():
        cfg = config_mod.new_config()
        cfg["paths"]["data"] = str(DATA_DIR)
        cfg["paths"]["cache"] = str(CACHE_DIR)
        config_mod.save(str(CONFIG_PATH), cfg)
    cfg = config_mod.load(str(CONFIG_PATH))
    changed = False
    if cfg["paths"].get("data") != str(DATA_DIR):
        cfg["paths"]["data"] = str(DATA_DIR)
        changed = True
    if cfg["paths"].get("cache") != str(CACHE_DIR):
        cfg["paths"]["cache"] = str(CACHE_DIR)
        changed = True
    if changed:
        config_mod.save(str(CONFIG_PATH), cfg)
    return cfg


def cleanup_downloads() -> None:
    """Delete PDFs cached for printing (keeps index, thumbnails, settings)."""
    try:
        for name in ("files", "converted"):
            shutil.rmtree(CACHE_DIR / name, ignore_errors=True)
    except OSError:
        pass
    try:
        for part in CACHE_DIR.rglob("*.part"):
            try:
                part.unlink()
            except OSError:
                pass
    except OSError:
        pass
    try:
        cutoff = time.time() - 30 * 24 * 3600
        thumbs = CACHE_DIR / "thumbs"
        if thumbs.is_dir():
            for thumb in thumbs.glob("*.png"):
                try:
                    if thumb.stat().st_mtime < cutoff:
                        thumb.unlink()
                except OSError:
                    pass
    except OSError:
        pass


def health_ok(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/health", timeout=timeout) as resp:
            data = json.load(resp)
        return bool(data.get("ok"))
    except Exception:  # noqa: BLE001
        return False


def existing_instance() -> str | None:
    try:
        data = json.loads(RUNTIME_PATH.read_text(encoding="utf-8"))
        pid = int(data.get("pid") or 0)
        url = str(data.get("url") or "")
        os.kill(pid, 0)
    except Exception:  # noqa: BLE001
        return None
    if url and health_ok(url):
        return url
    return None


def show_message(title: str, message: str, error: bool = False) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        if error:
            messagebox.showerror(title, message, parent=root)
        else:
            messagebox.showinfo(title, message, parent=root)
        root.destroy()
    except Exception:  # noqa: BLE001
        pass


def open_url(url: str) -> None:
    try:
        subprocess.Popen(
            ["open", url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


def prune_runtime_file() -> None:
    try:
        RUNTIME_PATH.unlink()
    except OSError:
        pass


class Launcher:
    def __init__(self) -> None:
        self.root = None
        self.base = resource_root()
        self.cfg: dict = {}
        self.db = None
        self.library = None
        self.engine = None
        self.app = None
        self.server = None
        self.server_thread = None
        self.stop_event = threading.Event()
        self.cleaned = False
        self.quitting = False
        self.printer_var = None
        self.library_var = None

    # ------------------------------------------------------------- startup
    def start_server(self) -> None:
        self.cfg = load_config()
        cleanup_downloads()
        self.db = DB(str(DATA_DIR / "library.db"))
        self.library = Library(self.cfg, self.db, str(self.base))
        self.engine = PrintEngine(
            self.cfg, self.db, str(self.base), self.library,
            dry_run=bool(self.cfg.get("printing", {}).get("dry_run")),
        )
        self.app = App(
            self.cfg,
            str(self.base),
            self.db,
            self.library,
            self.engine,
            server_mod.build_urls(self.cfg["host"], int(self.cfg["port"] or 8080)),
            config_path=str(CONFIG_PATH),
        )
        self.server = server_mod.make_server(
            self.app, self.cfg["host"], int(self.cfg["port"] or 8080)
        )
        self.app.cfg["port"] = self.server.server_address[1]
        self.app.urls = server_mod.build_urls(self.cfg["host"], self.app.cfg["port"])
        self.server_thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.4},
            name="http",
            daemon=True,
        )
        self.server_thread.start()
        if not os.environ.get("PS_APP_NO_SYNC"):
            self.library.start()
        if not self.engine.dry_run:
            threading.Thread(target=self._poll_jobs, name="jobs", daemon=True).start()
        try:
            RUNTIME_PATH.write_text(
                json.dumps(
                    {
                        "pid": os.getpid(),
                        "url": self.app.urls["local"],
                        "lan": self.app.urls["lan"],
                        "bonjour": self.app.urls["bonjour"],
                    }
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _poll_jobs(self) -> None:
        while not self.stop_event.wait(4):
            try:
                self.engine.poll()
            except Exception:  # noqa: BLE001
                logging.getLogger("printstation.launcher").exception("job poll failed")

    # ------------------------------------------------------------------ UI
    def build_ui(self) -> None:
        import tkinter as tk

        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.configure(bg=BG)
        self.root.geometry("680x560")
        self.root.minsize(640, 520)
        self.root.resizable(True, True)
        self.root.protocol("WM_DELETE_WINDOW", self.quit_and_clean)
        try:
            self.root.createcommand("tk::mac::Quit", self.quit_and_clean)
        except Exception:  # noqa: BLE001
            pass
        self.root.bind_all("<Command-q>", self.quit_and_clean)

        try:
            self.logo_image = tk.PhotoImage(
                file=str(self.base / "macapp" / "logo.png")
            )
            self.root.iconphoto(True, self.logo_image)
            self.logo_small = self.logo_image.subsample(2)
        except Exception:  # noqa: BLE001
            self.logo_image = None
            self.logo_small = None

        # Header
        header = tk.Frame(self.root, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        header.pack(fill="x")
        tk.Frame(header, bg=INK_SOFT, height=4).pack(fill="x")
        header_row = tk.Frame(header, bg=CARD)
        header_row.pack(fill="x", padx=24, pady=16)
        if self.logo_small is not None:
            tk.Label(header_row, image=self.logo_small, bg=CARD).pack(side="left")
        brand = tk.Frame(header_row, bg=CARD)
        brand.pack(side="left", padx=14)
        tk.Label(
            brand, text="TANJIM'S KHAN'S", bg=CARD, fg=SKY,
            font=("Avenir Next", 10, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand, text="Print Station", bg=CARD, fg=INK,
            font=("Avenir Next", 22, "bold"),
        ).pack(anchor="w", pady=(0, 0))
        tk.Label(
            brand, text="SHSAT · Common Core · Regents", bg=CARD, fg=MUTED,
            font=("Avenir Next", 10),
        ).pack(anchor="w")

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=24, pady=18)

        # Status card
        status_card = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        status_card.pack(fill="x")
        tk.Label(
            status_card, text="●", bg=CARD, fg=OK, font=("Arial", 14),
        ).pack(side="left", padx=(16, 6), pady=12)
        status_text = tk.Frame(status_card, bg=CARD)
        status_text.pack(side="left", fill="x", expand=True, pady=10)
        tk.Label(
            status_text, text="Print Station is running", bg=CARD, fg=INK,
            font=("Avenir Next", 13, "bold"),
        ).pack(anchor="w")
        self.printer_var = tk.StringVar(value="Printer: checking…")
        tk.Label(
            status_text, textvariable=self.printer_var, bg=CARD, fg=MUTED,
            font=("Avenir Next", 10),
        ).pack(anchor="w")
        self.library_var = tk.StringVar(value="Library: starting…")
        tk.Label(
            status_text, textvariable=self.library_var, bg=CARD, fg=MUTED,
            font=("Avenir Next", 10),
        ).pack(anchor="w")

        # Addresses
        tk.Label(
            body, text="Staff on the branch wifi open:", bg=BG, fg=INK,
            font=("Avenir Next", 11, "bold"),
        ).pack(anchor="w", pady=(16, 6))
        addr_card = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        addr_card.pack(fill="x")
        rows = [
            ("This Mac", self.app.urls.get("local", "")),
            ("Branch", self.app.urls.get("lan", "")),
            ("Bonjour", self.app.urls.get("bonjour", "")),
        ]
        for index, (label, value) in enumerate(rows):
            tk.Label(
                addr_card, text=label, bg=CARD, fg=MUTED, width=9, anchor="w",
                font=("Avenir Next", 10),
            ).grid(row=index, column=0, sticky="w", padx=(16, 4), pady=6)
            tk.Label(
                addr_card, text=value, bg=CARD, fg=INK, anchor="w",
                font=("Menlo", 11),
            ).grid(row=index, column=1, sticky="w", padx=(0, 16), pady=6)

        # Buttons
        actions = tk.Frame(body, bg=BG)
        actions.pack(fill="x", pady=(18, 0))
        tk.Button(
            actions, text="Open Print Station", command=self.open_browser,
            default="active", padx=14, pady=7,
        ).pack(side="left")
        tk.Button(
            actions, text="Copy branch link", command=self.copy_link,
            padx=12, pady=7,
        ).pack(side="left", padx=8)
        tk.Button(
            actions, text="Admin settings", command=self.open_admin,
            padx=12, pady=7,
        ).pack(side="left")
        tk.Button(
            actions, text="Quit & free space", command=self.quit_and_clean,
            padx=12, pady=7,
        ).pack(side="right")

        tk.Label(
            body,
            text="Keep this window open while people are printing. Closing it stops the site\n"
                 "and removes the PDFs downloaded for printing today. If macOS asks about\n"
                 "local network or incoming connections, choose Allow.",
            bg=BG, fg=MUTED, justify="left", font=("Avenir Next", 10),
        ).pack(anchor="w", pady=(16, 0))

        self.root.after(3000, self.refresh_status)

    def refresh_status(self) -> None:
        if self.quitting or self.root is None:
            return
        try:
            card = self.engine.printer_card()
            state = card.get("state", "")
            display = card.get("display", "No printer")
            if state in ("idle", "processing"):
                self.printer_var.set(f"Printer: {display} · {state}")
            else:
                self.printer_var.set(f"Printer: {display} — {state or 'check System Settings'}")
        except Exception:  # noqa: BLE001
            self.printer_var.set("Printer: unavailable")
        try:
            counts = self.db.counts()
            states = self.library.status()
            syncing = any(
                value.get("status") == "syncing" for value in states.values()
            )
            self.library_var.set(
                f"Library: {counts.get('files', 0):,} files"
                + (" · syncing…" if syncing else "")
            )
        except Exception:  # noqa: BLE001
            self.library_var.set("Library: unavailable")
        self.root.after(5000, self.refresh_status)

    # ------------------------------------------------------------- actions
    def open_browser(self, _event=None) -> None:
        if self.app is not None:
            open_url(self.app.urls["local"])

    def open_admin(self) -> None:
        if self.app is not None:
            open_url(
                self.app.urls["local"] + "/admin?key=" + self.cfg["access"]["admin_key"]
            )

    def copy_link(self) -> None:
        if self.app is None or self.root is None:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.app.urls["lan"])
            self.root.update()
            self.printer_var.set("Branch link copied to the clipboard.")
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------- shutdown
    def cleanup_once(self) -> None:
        if self.cleaned:
            return
        self.cleaned = True
        self.stop_event.set()
        try:
            if self.library is not None:
                self.library.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.server is not None:
                if self.server_thread is not None and self.server_thread.is_alive():
                    self.server.shutdown()
                self.server.server_close()
        except Exception:  # noqa: BLE001
            pass
        cleanup_downloads()
        prune_runtime_file()

    def quit_and_clean(self, _event=None) -> None:
        if self.quitting:
            return
        self.quitting = True
        try:
            if self.printer_var is not None:
                self.printer_var.set("Stopping and freeing space…")
            if self.root is not None:
                self.root.update_idletasks()
        except Exception:  # noqa: BLE001
            pass
        self.cleanup_once()
        try:
            if self.root is not None:
                self.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def run(self) -> None:
        try:
            self.start_server()
        except SystemExit as exc:
            # Another copy is already running (or the port is unavailable).
            self._show_fatal(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("printstation.launcher").exception("startup failed")
            self._show_fatal(str(exc))
            return
        self.build_ui()
        atexit.register(self.cleanup_once)
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:  # noqa: BLE001
            pass
        if not os.environ.get("PS_APP_NO_BROWSER"):
            self.open_browser()
        auto = os.environ.get("PS_APP_AUTO_QUIT")
        if auto:
            try:
                self.root.after(int(float(auto) * 1000), self.quit_and_clean)
            except ValueError:
                pass
        self.root.mainloop()

    def _show_fatal(self, message: str) -> None:
        show_message("Print Station", message, error=True)


def main() -> None:
    ensure_dirs()
    logging.basicConfig(
        filename=str(APP_SUPPORT / "launcher.log"),
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )

    running = existing_instance()
    if running:
        open_url(running)
        return

    # If an older terminal install is running, explain how to switch rather
    # than silently opening the old one.
    try:
        cfg = load_config()
        port = int(cfg.get("port") or 8080)
        running = server_mod.already_running(port)
        if running:
            show_message(
                APP_NAME,
                f"Print Station {running} is already running on this Mac.\n\n"
                "If that is the older terminal version, close it first "
                "(Ctrl-C in its window, or run Close Print Station.command), "
                "then open this app again.",
            )
            return
    except Exception:  # noqa: BLE001
        pass

    launcher = Launcher()
    launcher.run()


if __name__ == "__main__":
    main()
