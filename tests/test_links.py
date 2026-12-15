import pytest

from portal.sources import links


def test_drive_folder_link_variants():
    expected = "1xQBSsX2REtiB4tjl9orbinXuoGJr8MtB"
    for link in (
        f"https://drive.google.com/drive/folders/{expected}?usp=sharing",
        f"https://drive.google.com/drive/u/0/folders/{expected}",
        f"https://drive.google.com/open?id={expected}",
        f"https://drive.google.com/folderview?id={expected}",
        expected,
    ):
        assert links.parse_folder_link(link) == {"type": "drive", "folder_id": expected}


def test_dropbox_link_is_normalised():
    parsed = links.parse_folder_link(
        "https://www.dropbox.com/scl/fo/abc/def?dl=0&rlkey=key1&st=xyz"
    )
    assert parsed["type"] == "dropbox"
    assert parsed["url"] == "https://www.dropbox.com/scl/fo/abc/def?rlkey=key1&st=xyz"


def test_file_links_are_rejected():
    with pytest.raises(ValueError, match="file link"):
        links.parse_folder_link("https://drive.google.com/file/d/1abcDEFghiJKLmnoPQRstUVwxyz012345/view")
    with pytest.raises(ValueError, match="file link"):
        links.parse_folder_link("https://www.dropbox.com/scl/fi/abc/def.pdf?dl=0")


def test_unsupported_host_is_rejected():
    with pytest.raises(ValueError, match="Unsupported"):
        links.parse_folder_link("https://example.com/folder")


def test_build_source_duplicate_and_default_label():
    existing = [
        {
            "id": "drive",
            "type": "drive",
            "enabled": True,
            "label": "Fall 2026 - Common Core",
            "folder_id": "1xQBSsX2REtiB4tjl9orbinXuoGJr8MtB",
        }
    ]
    with pytest.raises(ValueError, match="already added"):
        links.build_source(
            "https://drive.google.com/drive/folders/1xQBSsX2REtiB4tjl9orbinXuoGJr8MtB",
            "",
            existing,
        )
    new = links.build_source(
        "https://drive.google.com/drive/folders/1ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ",
        "  Regents   Prep ",
        existing,
    )
    assert new["type"] == "drive"
    assert new["label"] == "Regents Prep"
    assert new["id"].startswith("drive-")
    assert new["folder_id"] == "1ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ"

    unnamed = links.build_source(
        "https://www.dropbox.com/scl/fo/abc/def?dl=0&rlkey=xyz",
        "",
        existing,
    )
    assert unnamed["label"] == "Dropbox"
    assert unnamed["url"] == "https://www.dropbox.com/scl/fo/abc/def?rlkey=xyz"
