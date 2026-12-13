"""CUPS printing: capability discovery, job submission, tracking, cancel."""

from __future__ import annotations

import logging
import re
import secrets
import subprocess
import threading
import time

log = logging.getLogger("printstation.printing")

OPTION_LABELS = {
    "duplex": {"None": "Single-sided", "DuplexNoTumble": "Double-sided (long edge)",
               "DuplexTumble": "Double-sided (short edge)"},
    # The Kyocera finisher places these templates at the 180-degree opposite
    # corner from the IPP name (verified on the branch TASKalfa: the PPD's
    # staple-top-left / SinglePortrait lands bottom-right on the sheet).  The
    # labels below describe the corner the paper actually comes out with, and
    # the values are the ones that produce it.
    "staple": {
        "None": "No staple",
        "SingleRevPortrait": "Top left",
        "SingleRevLandscape": "Top right",
        "SingleLandscape": "Bottom left",
        "SinglePortrait": "Bottom right",
        "DualRevLandscape": "2 staples - top edge",
        "DualRevPortrait": "2 staples - left edge",
        "DualPortrait": "2 staples - right edge",
        "DualLandscape": "2 staples - bottom edge",
    },
    "output": {"Tray1": "Main output tray", "Stacker1": "Stacker (offset)"},
    "tray": {"auto": "Auto select", "by-pass-tray": "Bypass tray", "tray-1": "Tray 1",
             "tray-2": "Tray 2"},
    "media": {
        "auto": "Plain paper (auto)",
        "stationery": "Plain paper",
        "stationery-coated": "Coated paper",
        "stationery-preprinted": "Preprinted",
        "stationery-letterhead": "Letterhead",
        "stationery-lightweight": "Lightweight",
        "stationery-heavyweight": "Heavyweight",
        "stationery-fine": "Fine paper",
        "stationery-colored": "Colored paper",
        "stationery-prepunched": "Pre-punched",
        "stationery-bond": "Bond",
        "photographic": "Photographic",
        "cardstock": "Cardstock",
        "labels": "Labels",
        "tab-stock": "Tab stock",
        "transparency": "Transparency",
        "envelope": "Envelope",
    },
    "paper": {},
    "quality": {"Draft": "Draft", "Normal": "Normal", "High": "High"},
}

# Human-friendly paper names (PPD uses these exact tokens).
PAPER_ORDER = ["Letter", "Legal", "Tabloid", "A4", "A3", "A5", "Statement", "Executive", "Folio", "Officio", "B5"]


class PrintError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class PrintEngine:
    def __init__(self, cfg: dict, db, base_dir: str, library, dry_run: bool = False):
        self.cfg = cfg
        self.db = db
        self.base = base_dir
        self.library = library
        self.dry_run = bool(dry_run or cfg.get("printing", {}).get("dry_run"))
        self._printers: list[dict] | None = None
        self._printers_at = 0.0
        self._poll_lock = threading.Lock()
        self._dry_counter = 0

    # ----------------------------------------------------------- discovery
    def _run(self, cmd: list[str], timeout: int = 20) -> tuple[int, str, str]:
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return res.returncode, res.stdout or "", res.stderr or ""
        except FileNotFoundError:
            return 127, "", "CUPS command not found"
        except subprocess.TimeoutExpired:
            return 124, "", "command timed out"

    def printers(self, force: bool = False) -> list[dict]:
        if not force and self._printers is not None and time.time() - self._printers_at < 60:
            return self._printers
        printers = self._discover()
        self._printers = printers
        self._printers_at = time.time()
        return printers

    def _discover(self) -> list[dict]:
        rc, out, _err = self._run(["lpstat", "-p"])
        default = ""
        if rc == 0:
            m = re.search(r"system default destination:\s*(\S+)", out)
            default = m.group(1) if m else ""
            if not default:
                for line in out.splitlines():
                    dm = re.search(r"default destination:\s*(\S+)", line)
                    if dm:
                        default = dm.group(1)
        queues: list[tuple[str, str]] = []
        for line in out.splitlines():
            m = re.match(r"printer\s+(\S+)\s+is\s+(.*?)\.\s*(?:enabled|disabled)", line)
            if not m:
                continue
            name, state_text = m.group(1), m.group(2).lower()
            if state_text.startswith("now printing"):
                state = "processing"
            elif state_text.startswith("disabled"):
                state = "disabled"
            elif "idle" in state_text:
                state = "idle"
            else:
                state = "unknown"
            queues.append((name, state))
        # lpstat -p omits the default flag; cross-check with lpstat -d
        _rc2, dout, _e2 = self._run(["lpstat", "-d"])
        dm = re.search(r"default destination:\s*(\S+)", dout)
        if dm:
            default = dm.group(1)
        result = []
        for name, state in queues:
            caps = self._capabilities(name)
            result.append(
                {
                    "name": name,
                    "display": name.replace("_", " "),
                    "state": state,
                    "is_default": name == default,
                    "capabilities": caps,
                }
            )
        return result

    def _capabilities(self, queue: str) -> dict:
        rc, out, _err = self._run(["lpoptions", "-p", queue, "-l"])
        raw: dict[str, dict] = {}
        if rc == 0:
            for line in out.splitlines():
                line = line.strip()
                if not line or ":" not in line:
                    continue
                head, values = line.split(":", 1)
                if "/" in head:
                    opt_name, label = head.split("/", 1)
                else:
                    opt_name, label = head, head
                opt_name = opt_name.strip()
                tokens = values.split()
                if not tokens:
                    continue
                parsed = []
                for token in tokens:
                    is_default = token.startswith("*")
                    parsed.append((token.lstrip("*"), is_default))
                raw[opt_name] = {"label": label.strip(), "values": parsed}

        def entries(opt_name: str, key: str, allowed: set[str] | None = None) -> list[dict]:
            opt = raw.get(opt_name)
            if not opt:
                return []
            outvals = []
            for value, is_default in opt["values"]:
                if allowed is not None and value not in allowed:
                    continue
                outvals.append(
                    {
                        "value": value,
                        "label": OPTION_LABELS.get(key, {}).get(value, value),
                        "default": is_default,
                    }
                )
            return outvals

        caps: dict[str, list[dict]] = {}
        duplex = entries("Duplex", "duplex")
        if duplex:
            caps["duplex"] = duplex
        staple = entries("StapleLocation", "staple")
        if staple:
            order = {
                "None": 0, "SingleRevPortrait": 1, "SingleRevLandscape": 2,
                "SingleLandscape": 3, "SinglePortrait": 4,
                "DualRevLandscape": 5, "DualRevPortrait": 6,
                "DualPortrait": 7, "DualLandscape": 8,
            }
            staple.sort(key=lambda entry: order.get(entry["value"], 99))
            caps["staple"] = staple
        output = entries("OutputBin", "output")
        if output:
            caps["output"] = output
        tray = entries("InputSlot", "tray")
        if tray:
            caps["tray"] = tray
        paper = entries("PageSize", "paper", allowed=set(PAPER_ORDER))
        if paper:
            caps["paper"] = [{"value": "auto", "label": "Auto (from file)", "default": True}] + paper
        media = entries("MediaType", "media")
        if media:
            plain = [m for m in media if m["value"] == "auto"]
            if not plain:
                media.insert(0, {"value": "auto", "label": "Plain paper (auto)", "default": False})
            caps["media"] = media
        quality = entries("cupsPrintQuality", "quality")
        if quality:
            caps["quality"] = quality
        if "Collate" in raw:
            caps["collate"] = True
        return caps

    def preferred(self) -> str:
        want = self.cfg.get("printer", {}).get("preferred", "")
        for printer in self.printers():
            if printer["name"] == want:
                return want
        for printer in self.printers():
            if printer["is_default"]:
                return printer["name"]
        return self.printers()[0]["name"] if self.printers() else ""

    def printer_card(self, queue: str | None = None) -> dict:
        queue = queue or self.preferred()
        for printer in self.printers():
            if printer["name"] == queue:
                return printer
        return {"name": queue, "display": queue.replace("_", " "),
                "state": "missing", "is_default": False, "capabilities": {}}

    # -------------------------------------------------------------- submit
    def submit(self, lines: list[dict], printer_name: str | None, user_name: str,
               client_ip: str) -> dict:
        if not self.dry_run:
            printers = {p["name"]: p for p in self.printers()}
            if not printers:
                raise PrintError(
                    "No printers are configured on this Mac. Add the Kyocera in "
                    "System Settings > Printers & Scanners, then try again.", 503,
                )
            queue = printer_name or self.preferred()
            if queue not in printers:
                raise PrintError(f"Unknown printer: {queue}", 503)
            if printers[queue]["state"] == "disabled":
                raise PrintError(f"{printers[queue]['display']} is disabled in CUPS.", 503)
        else:
            queue = printer_name or self.preferred() or "dry-run"

        if not lines:
            raise PrintError("Select at least one file to print.")
        if len(lines) > int(self.cfg["printing"]["lines_max"]):
            raise PrintError(f"Too many files in one request (limit {self.cfg['printing']['lines_max']}).")

        prepared = []
        failures = []
        total_pages = 0
        for line in lines:
            source = line.get("source")
            remote_id = line.get("remote_id")
            try:
                row = self._resolve(line)
                copies = self._copies(line)
                meta = row["_meta"]
            except PrintError as exc:
                failures.append({"source": source, "remote_id": remote_id, "job": None,
                                 "lp_id": None, "status": "failed", "error": str(exc)})
                continue
            except Exception as exc:  # noqa: BLE001 - one bad file must not block the rest
                failures.append({"source": source, "remote_id": remote_id, "job": None,
                                 "lp_id": None, "status": "failed", "error": str(exc)})
                continue
            pages = int(meta.get("pages") or 0)
            total_pages += pages * copies
            prepared.append({"row": row, "copies": copies, "options": line.get("options") or {}, "meta": meta})

        if not prepared:
            detail = failures[0]["error"] if failures else "No printable files were selected."
            raise PrintError(detail, 400)

        max_pages = int(self.cfg["printing"]["pages_max"])
        if total_pages > max_pages:
            raise PrintError(
                f"This request is {total_pages} pages; the limit is {max_pages} pages. "
                "Split it into smaller batches."
            )

        results = []
        request_id = secrets.token_hex(4)
        printer_label = self.printer_card(queue)["display"] if not self.dry_run else "dry-run"
        for item in prepared:
            line = item["row"]
            job_id = secrets.token_hex(6)
            payload = {
                "request_id": request_id,
                "source": line["source"],
                "remote_id": line["remote_id"],
                "name": line["name"],
                "copies": item["copies"],
                "options": item["options"],
                "pages": int(item["meta"].get("pages") or 0),
                "paper": item["meta"].get("paper"),
            }
            self.db.add_job(
                job_id, queue, user_name, payload,
                int(item["meta"].get("pages") or 0) * item["copies"],
                "submitted", client_ip,
            )
            try:
                path = self._ensure_file(item["row"])
                cmd = self._build_command(
                    item["row"], path, item["copies"], item["options"], queue,
                    item["meta"].get("paper") or "Letter", user_name,
                )
                lp_id = self._submit_one(cmd)
                self.db.update_job(job_id, lp_id=lp_id, status="queued")
                results.append(
                    {"source": line["source"], "remote_id": line["remote_id"],
                     "job": job_id, "lp_id": lp_id, "status": "queued", "error": None}
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("job submission failed")
                self.db.update_job(job_id, status="failed", error=str(exc))
                results.append(
                    {"source": line["source"], "remote_id": line["remote_id"],
                     "job": job_id, "lp_id": None, "status": "failed", "error": str(exc)}
                )
        results.extend(failures)
        if results and all(r["status"] == "failed" for r in results):
            raise PrintError(results[0]["error"] or "The print jobs could not be submitted.", 400)
        return {"request_id": request_id, "printer": printer_label, "jobs": results}

    def _resolve(self, line: dict) -> dict:
        source = line.get("source")
        remote_id = line.get("remote_id")
        if source not in ("drive", "dropbox") or not remote_id:
            raise PrintError("Invalid file reference.")
        row = self.db.get_file_by_remote(source, remote_id)
        if not row:
            raise PrintError("That file is no longer in the library; refresh the page.")
        if not row["printable"]:
            raise PrintError(row["why"] or "That file cannot be printed from here.")
        try:
            meta = self.library.meta(row)
        except PrintError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PrintError(str(exc)) from None
        if not meta.get("pages"):
            raise PrintError(f"Could not read {row['name']}; the PDF may be damaged or protected.")
        row = dict(row)
        row["_meta"] = meta
        return row

    def _copies(self, line: dict) -> int:
        try:
            copies = int(line.get("copies", 1))
        except (TypeError, ValueError):
            raise PrintError("Copies must be a number.") from None
        low, high = 1, int(self.cfg["printing"]["copies_max"])
        if not low <= copies <= high:
            raise PrintError(f"Copies must be between {low} and {high}.")
        return copies

    def _ensure_file(self, row: dict) -> str:
        return self.library.ensure_cached(row)

    def _build_command(self, row: dict, path: str, copies: int, options: dict,
                       queue: str, paper: str, user_name: str) -> list[str]:
        caps = self._capability_values(queue)
        cmd = ["lp", "-d", queue, "-n", str(copies),
               "-t", f"{user_name or 'Print Station'} - {row['name']}"[:120]]

        def add(option: str, value: str | None = None) -> None:
            if option not in caps:
                return
            if value is not None and value not in caps[option]:
                return
            if value is None:
                cmd.extend(["-o", option])
            else:
                cmd.extend(["-o", f"{option}={value}"])

        duplex = options.get("duplex")
        if duplex and duplex != "None":
            add("Duplex", duplex)
        staple = options.get("staple")
        if staple and staple != "None":
            add("StapleLocation", staple)
        output = options.get("output")
        if output:
            add("OutputBin", output)
        tray = options.get("tray")
        if tray and tray != "auto":
            add("InputSlot", tray)
        media = options.get("media")
        if media and media != "auto":
            add("MediaType", media)
        quality = options.get("quality")
        if quality:
            add("cupsPrintQuality", quality)
        requested_paper = options.get("paper") or "auto"
        chosen = paper if requested_paper == "auto" else requested_paper
        if chosen:
            add("PageSize", chosen)
        if options.get("fit", True):
            cmd.extend(["-o", "fit-to-page"])
        if copies > 1 and caps.get("Collate"):
            add("Collate", "True")
        cmd.append(path)
        return cmd

    def _capability_values(self, queue: str) -> dict[str, set[str]]:
        card = self.printer_card(queue)
        out: dict[str, set[str]] = {}
        for key, values in (card.get("capabilities") or {}).items():
            if key == "collate":
                out["Collate"] = {"True", "False"}
                continue
            cups_name = {"duplex": "Duplex", "staple": "StapleLocation", "output": "OutputBin",
                         "tray": "InputSlot", "paper": "PageSize", "media": "MediaType",
                         "quality": "cupsPrintQuality"}.get(key)
            if cups_name:
                out[cups_name] = {v["value"] for v in values}
        return out

    def _submit_one(self, cmd: list[str]) -> str:
        if self.dry_run:
            self._dry_counter += 1
            log.info("dry-run: %s", " ".join(cmd))
            return f"dryrun-{self._dry_counter}"
        rc, out, err = self._run(cmd, timeout=int(self.cfg["printing"].get("request_timeout", 120)))
        if rc != 0:
            raise PrintError((err or out).strip() or "lp failed")
        match = re.search(r"request id is (\S+)", out)
        return match.group(1) if match else ""

    # ---------------------------------------------------------------- poll
    def poll(self) -> None:
        if not self._poll_lock.acquire(blocking=False):
            return
        try:
            jobs = self.db.active_jobs()
            if not jobs:
                return
            by_printer: dict[str, list[dict]] = {}
            for job in jobs:
                by_printer.setdefault(job["printer"] or "", []).append(job)
            for printer, printer_jobs in by_printer.items():
                active = self._queue_jobs(printer, completed=False)
                completed = self._queue_jobs(printer, completed=True)
                for job in printer_jobs:
                    self._update_from_cups(job, active, completed)
        finally:
            self._poll_lock.release()

    def _queue_jobs(self, printer: str, completed: bool) -> set[str]:
        if not printer:
            return set()
        cmd = ["lpstat", "-o", printer]
        if completed:
            cmd = ["lpstat", "-W", "completed", "-o", printer]
        rc, out, _err = self._run(cmd)
        if rc != 0:
            return set()
        ids = set()
        for line in out.splitlines():
            token = line.split()[0] if line.split() else ""
            if token:
                ids.add(token)
        return ids

    def _update_from_cups(self, job: dict, active: set[str], completed: set[str]) -> None:
        lp_id = job.get("lp_id") or ""
        if self.dry_run or lp_id.startswith("dryrun-"):
            if time.time() - (job["created_at"] or 0) > 4:
                self.db.update_job(job["id"], status="completed")
            return
        if lp_id and lp_id in completed:
            self.db.update_job(job["id"], status="completed")
            return
        if lp_id and lp_id in active:
            if job["status"] in ("submitted", "queued"):
                self.db.update_job(job["id"], status="processing")
            return
        age = time.time() - (job["created_at"] or 0)
        if age > 300:
            self.db.update_job(
                job["id"], status="failed",
                error="Job is no longer in the CUPS queue (it may have been canceled).",
            )

    # -------------------------------------------------------------- cancel
    def cancel(self, job_id: str) -> bool:
        job = self.db.get_job(job_id)
        if not job:
            raise PrintError("Job not found.", 404)
        if job["status"] in ("completed", "canceled", "failed"):
            return True
        lp_id = job.get("lp_id")
        if lp_id and not self.dry_run and not lp_id.startswith("dryrun-"):
            rc, _out, err = self._run(["cancel", lp_id])
            if rc != 0 and "not found" not in (err or "").lower():
                log.warning("cancel failed for %s: %s", lp_id, err)
        self.db.update_job(job_id, status="canceled")
        return True

    # ------------------------------------------------------------- test page
    def test_page(self, printer_name: str | None = None, user_name: str = "Admin") -> dict:
        queue = printer_name or self.preferred()
        data = make_test_pdf()
        import os
        import tempfile

        fd, path = tempfile.mkstemp(prefix="ps-test-", suffix=".pdf")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            cmd = ["lp", "-d", queue, "-n", "1", "-t", "Print Station test page", path]
            if self.dry_run:
                return {"lp_id": "dryrun-test", "detail": "dry-run: no job sent"}
            rc, out, err = self._run(cmd)
            if rc != 0:
                raise PrintError((err or out).strip() or "lp failed")
            match = re.search(r"request id is (\S+)", out)
            return {"lp_id": match.group(1) if match else "", "detail": out.strip()}
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def jobs_payload(self, limit: int = 20) -> list[dict]:
        import json

        self.poll()
        out = []
        for row in self.db.recent_jobs(limit):
            try:
                payload = json.loads(row["payload"])
            except Exception:  # noqa: BLE001
                payload = {}
            out.append(
                {
                    "id": row["id"],
                    "lp_id": row["lp_id"],
                    "status": row["status"],
                    "printer": self.printer_card(row["printer"])["display"] if row["printer"] else "",
                    "name": row["name"],
                    "lines": [{"name": payload.get("name"), "copies": payload.get("copies", 1)}],
                    "pages": row["pages"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "error": row["error"],
                }
            )
        return out


_APP = None


def set_app(app) -> None:
    global _APP
    _APP = app


def get_app():
    return _APP


def make_test_pdf() -> bytes:
    """A tiny one-page PDF used by the admin test-print button."""
    content = (
        b"BT /F1 26 Tf 72 700 Td (Print Station test page) Tj ET\n"
        b"BT /F1 12 Tf 72 660 Td (If you can read this, the CUPS print pipeline works.) Tj ET\n"
        b"BT /F1 10 Tf 72 630 Td (Sent from the admin page at "
        + time.strftime("%Y-%m-%d %H:%M").encode()
        + b") Tj ET\n"
    )
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(buf)
    buf += f"xref\n0 {len(objects) + 1}\n".encode()
    buf += b"0000000000 65535 f \n"
    for offset in offsets:
        buf += f"{offset:010d} 00000 n \n".encode()
    buf += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(buf)
