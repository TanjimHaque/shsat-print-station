"""Convert Office documents to PDF with LibreOffice when it is available.

Word/Excel/PowerPoint files in the shared folders are not printable through
CUPS directly.  The print station converts them to PDF on demand with the
LibreOffice headless converter, which gives good layout fidelity.  Everything
degrades to a clear message when LibreOffice is not installed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

CANDIDATES = [
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/opt/homebrew/bin/soffice",
    "/usr/local/bin/soffice",
    "/usr/bin/soffice",
]

OFFICE_EXTS = {".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".odt", ".odp", ".ods", ".rtf"}


class ConversionError(RuntimeError):
    pass


def find_soffice() -> str | None:
    env = os.environ.get("SOFFICE")
    if env and os.access(env, os.X_OK):
        return env
    for candidate in CANDIDATES:
        if os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which("soffice")
    return found


def conversion_available() -> bool:
    return find_soffice() is not None


def convert_to_pdf(src: str, dest: str) -> str:
    """Convert *src* to *dest* (PDF) using headless LibreOffice."""
    exe = find_soffice()
    if not exe:
        raise ConversionError(
            "This file is a Word/Excel document. Install LibreOffice to print it: "
            "brew install --cask libreoffice (or libreoffice.org)."
        )
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="ps-convert-")
    profile = os.path.join(tmpdir, "profile")
    try:
        cmd = [
            exe,
            "--headless",
            "--norestore",
            "--nolockcheck",
            f"-env:UserInstallation=file://{profile}",
            "--convert-to",
            "pdf",
            "--outdir",
            tmpdir,
            src,
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired as exc:
            raise ConversionError("Conversion timed out.") from exc
        stem = os.path.splitext(os.path.basename(src))[0]
        produced = os.path.join(tmpdir, stem + ".pdf")
        if not os.path.exists(produced):
            detail = (res.stderr or res.stdout or "").strip().replace("\n", " ")[:200]
            raise ConversionError(f"LibreOffice could not convert this file. {detail}")
        with open(produced, "rb") as fh:
            head = fh.read(5)
        if head != b"%PDF-":
            raise ConversionError("LibreOffice produced an unexpected file.")
        os.replace(produced, dest)
        return dest
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
