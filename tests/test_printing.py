import io

import pytest
from pypdf import PdfReader

from portal import config as config_mod
from portal.printing import PrintEngine, PrintError, make_test_pdf


def make_engine():
    cfg = config_mod.new_config()
    return PrintEngine(cfg, db=None, base_dir=".", library=None, dry_run=True)


CAPS = {
    "Duplex": {"None", "DuplexNoTumble", "DuplexTumble"},
    "StapleLocation": {"None", "SinglePortrait", "DualPortrait"},
    "OutputBin": {"Tray1", "Stacker1"},
    "InputSlot": {"auto", "tray-1"},
    "PageSize": {"auto", "Letter", "Legal"},
    "MediaType": {"auto", "stationery"},
    "cupsPrintQuality": {"Normal"},
    "Collate": {"True"},
}


def build(options, copies=1, paper="Letter"):
    engine = make_engine()
    engine._capability_values = lambda queue: CAPS
    return engine._build_command(
        {"name": "Worksheet.pdf"}, "/tmp/x.pdf", copies, options, "Q", paper, "Ms. Lee"
    )


def test_full_option_mapping():
    cmd = build(
        {
            "duplex": "DuplexNoTumble",
            "staple": "SinglePortrait",
            "output": "Tray1",
            "tray": "tray-1",
            "paper": "auto",
            "media": "stationery",
            "quality": "Normal",
            "fit": True,
        },
        copies=5,
        paper="Letter",
    )
    joined = " ".join(cmd)
    assert "-o Duplex=DuplexNoTumble" in joined
    assert "-o StapleLocation=SinglePortrait" in joined
    assert "-o OutputBin=Tray1" in joined
    assert "-o InputSlot=tray-1" in joined
    assert "-o PageSize=Letter" in joined
    assert "-o MediaType=stationery" in joined
    assert "-o cupsPrintQuality=Normal" in joined
    assert "-o fit-to-page" in joined
    assert "-o Collate=True" in joined
    assert cmd[cmd.index("-n") + 1] == "5"
    assert cmd[-1] == "/tmp/x.pdf"


def test_unsupported_values_are_dropped():
    cmd = build({"duplex": "DuplexTumble", "staple": "SingleRevPortrait", "fit": False})
    joined = " ".join(cmd)
    assert "DuplexTumble" in joined
    assert "SingleRevPortrait" not in joined
    assert "fit-to-page" not in joined


def test_explicit_paper_beats_detected_paper():
    cmd = build({"paper": "Legal"}, paper="Letter")
    assert "-o PageSize=Legal" in " ".join(cmd)


def test_no_collate_for_single_copy():
    cmd = build({"duplex": "DuplexNoTumble"}, copies=1)
    assert "Collate=True" not in " ".join(cmd)


def test_copies_bounds():
    engine = make_engine()
    assert engine._copies({"copies": 3}) == 3
    for bad in (0, -1, 100, "x"):
        with pytest.raises(PrintError):
            engine._copies({"copies": bad})


def test_test_pdf_is_valid():
    data = make_test_pdf()
    assert data.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 1
    box = reader.pages[0].mediabox
    assert int(box.width) == 612 and int(box.height) == 792


def test_staple_labels_match_physical_corners():
    from portal.printing import OPTION_LABELS

    labels = OPTION_LABELS["staple"]
    assert labels["SingleRevPortrait"] == "Top left"
    assert labels["SingleRevLandscape"] == "Top right"
    assert labels["SingleLandscape"] == "Bottom left"
    assert labels["SinglePortrait"] == "Bottom right"
    assert labels["None"] == "No staple"


def test_staple_order_is_spatial(monkeypatch):
    engine = make_engine()
    raw = (
        "StapleLocation/Staple Location: None *SinglePortrait SingleRevLandscape "
        "SingleLandscape SingleRevPortrait DualPortrait DualLandscape "
        "DualRevPortrait DualRevLandscape\n"
    )
    monkeypatch.setattr(engine, "_run", lambda cmd, timeout=20: (0, raw, ""))
    caps = engine._capabilities("Q")
    values = [entry["value"] for entry in caps["staple"]]
    assert values == [
        "None", "SingleRevPortrait", "SingleRevLandscape", "SingleLandscape",
        "SinglePortrait", "DualRevLandscape", "DualRevPortrait", "DualPortrait",
        "DualLandscape",
    ]
    top_left = [e for e in caps["staple"] if e["value"] == "SingleRevPortrait"][0]
    assert top_left["label"] == "Top left"
