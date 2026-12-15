from portal.sources.drive import parse_listing

FOLDER_PAGE = """
<!DOCTYPE html><html><body>
<div class="flip-entries">
<div class="flip-entry" id="entry-1AaBbCcDdEeFfGgHhIiJjKkLlMmNn" tabindex="0" role="link">
  <a href="https://drive.google.com/drive/folders/1AaBbCcDdEeFfGgHhIiJjKkLlMmNn" target="_blank">
    <div class="flip-entry-visual"><div class="flip-entry-icon"><div aria-label="Folder" class="x"></div></div></div>
    <div class="flip-entry-title">Week 5 &amp; 6</div>
  </a>
  <div class="flip-entry-last-modified"><div>Nov 18, 2026</div></div>
</div>
<div class="flip-entry" id="entry-1ZzYyXxWwVvUuTtSsRrQqPpOoNn" tabindex="0" role="link">
  <a href="https://drive.google.com/file/d/1ZzYyXxWwVvUuTtSsRrQqPpOoNn/view?usp=drive_web" target="_blank">
    <div class="flip-entry-visual"><div class="flip-entry-thumb"><img alt="PDF"></div></div>
    <div class="flip-entry-list-icon"><img src="https://drive-thirdparty.googleusercontent.com/16/type/application/pdf" alt=""/></div>
    <div class="flip-entry-title">SHSAT_26_12_12_CW.pdf</div>
  </a>
  <div class="flip-entry-last-modified"><div>Dec 10</div></div>
</div>
<div class="flip-entry" id="entry-1GgDdOoCcSsHhEeEeTtTtAaBbCc" tabindex="0" role="link">
  <a href="https://drive.google.com/file/d/1GgDdOoCcSsHhEeEeTtTtAaBbCc/view?usp=drive_web" target="_blank">
    <div class="flip-entry-visual"><div class="flip-entry-thumb"><img alt="Image"></div></div>
    <div class="flip-entry-list-icon"><img src="https://drive-thirdparty.googleusercontent.com/16/type/image%2Fpng" alt=""/></div>
    <div class="flip-entry-title">poster &lt;draft&gt;.png</div>
  </a>
  <div class="flip-entry-last-modified"><div>Dec 4, 2026</div></div>
</div>
</div></body></html>
"""


def test_parses_folders_and_files():
    folders, files = parse_listing(FOLDER_PAGE)
    assert [f["name"] for f in folders] == ["Week 5 & 6"]
    assert [f["name"] for f in files] == ["SHSAT_26_12_12_CW.pdf", "poster <draft>.png"]
    assert folders[0]["id"] == "1AaBbCcDdEeFfGgHhIiJjKkLlMmNn"
    assert files[0]["mime"] == "application/pdf"
    assert files[0]["printable"] is True
    assert files[1]["printable"] is False
    assert "cannot be printed" in files[1]["why"]


def test_dates_are_normalised():
    _folders, files = parse_listing(FOLDER_PAGE)
    assert files[0]["modified"].startswith("2026-")
    assert files[1]["modified"] == "2026-12-04"


def test_google_doc_is_convertible():
    page = """
    <div class="flip-entry" id="entry-1DocDocDocDocDocDocDocDocDoc" role="link">
      <a href="https://drive.google.com/file/d/1DocDocDocDocDocDocDocDocDoc/view"><div class="flip-entry-title">Lesson plan</div></a>
      <div class="flip-entry-list-icon"><img src="https://drive-thirdparty.googleusercontent.com/16/type/application%2Fvnd.google-apps.document" alt=""/></div>
    </div>
    """
    _folders, files = parse_listing(page)
    assert len(files) == 1
    assert files[0]["printable"] is True
    assert files[0]["ext"] == ".pdf"
    assert files[0]["convertible"] is True


def test_empty_page():
    assert parse_listing("<html></html>") == ([], [])


def test_crawl_uses_source_id_and_cache_paths(monkeypatch):
    from portal import config as config_mod
    from portal.sources import drive as drive_source

    cfg = config_mod.new_config()
    source = config_mod.source_by_id(cfg, "drive")
    source["id"] = "drive-second"
    source["label"] = "Regents Prep"
    source["folder_id"] = "rootFolder123456789012345"

    def fake_listing(folder_id, delay):
        if folder_id == source["folder_id"]:
            return (
                [{"id": "subFolder123456789012345", "name": "Week 1", "modified": ""}],
                [{
                    "id": "file123456789012345678901",
                    "name": "lesson.pdf",
                    "ext": ".pdf",
                    "modified": "2026-12-01",
                    "mime": "application/pdf",
                    "printable": True,
                    "why": None,
                    "office": False,
                    "convertible": False,
                }],
            )
        return ([], [])

    monkeypatch.setattr(drive_source, "_listing", fake_listing)
    files, folders, errors = drive_source.crawl(cfg, source)
    assert errors == []
    assert files[0]["id"] == "drive-second:file123456789012345678901"
    assert files[0]["remote_id"] == "file123456789012345678901"
    assert files[0]["rel_path"] == "files/drive-second/file123456789012345678901.pdf"
    assert files[0]["folder_path"] == "Regents Prep"
    paths = {folder["path"] for folder in folders}
    assert "Regents Prep" in paths
    assert "Regents Prep / Week 1" in paths
    assert all(folder["id"].startswith("drive-second:") for folder in folders)
