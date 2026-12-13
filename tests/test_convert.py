import os
import stat
import sys

import pytest

from portal import convert
from portal.printing import make_test_pdf


def test_missing_converter(monkeypatch, tmp_path):
    monkeypatch.delenv("SOFFICE", raising=False)
    monkeypatch.setattr(convert, "CANDIDATES", [])
    monkeypatch.setattr(convert.shutil, "which", lambda name: None)
    assert convert.find_soffice() is None
    with pytest.raises(convert.ConversionError):
        convert.convert_to_pdf(str(tmp_path / "a.docx"), str(tmp_path / "a.pdf"))


def test_convert_with_fake_soffice(monkeypatch, tmp_path):
    fixture = tmp_path / "fixture.pdf"
    fixture.write_bytes(make_test_pdf())
    fake = tmp_path / "soffice"
    fake.write_text(
        "#!/bin/sh\n"
        'outdir=""\n'
        'src=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in\n'
        '    --outdir) outdir="$2"; shift 2;;\n'
        '    *) src="$1"; shift;;\n'
        "  esac\n"
        "done\n"
        'stem="$(basename "$src")"\n'
        'stem="${stem%.*}"\n'
        f'cp "{fixture}" "$outdir/$stem.pdf"\n'
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("SOFFICE", str(fake))
    src = tmp_path / "lesson.docx"
    src.write_bytes(b"PK\x03\x04 fake docx")
    dest = tmp_path / "lesson.pdf"
    convert.convert_to_pdf(str(src), str(dest))
    assert dest.exists()
    assert dest.read_bytes().startswith(b"%PDF")
    assert convert.find_soffice() == str(fake)
