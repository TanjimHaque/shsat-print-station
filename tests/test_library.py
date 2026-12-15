from portal.library import Library, _paper_from_box


def test_tags_for_classwork_answer_key():
    tags = Library.tags(
        "SHSAT_26_12_12_CW_Answers.pdf",
        "Fall 2026 - Common Core / Fall Week 15 / Classwork / Grade 3 / ELA",
    )
    assert "Classwork" in tags
    assert "Answers" in tags
    assert "Grade 3" in tags
    assert "Week 15" in tags
    assert "ELA" in tags


def test_tags_for_workshop_and_past():
    tags = Library.tags("SHSAT_26_11_22_WS.pdf", "SHSAT Weekly / Workshop / Past")
    assert "Workshop" in tags
    assert "Past" in tags


def test_tags_for_homework():
    tags = Library.tags("SHSAT_26_12_12_HW.pdf", "SHSAT Weekly")
    assert "Homework" in tags


def test_paper_detection():
    assert _paper_from_box(612, 792) == "Letter"
    assert _paper_from_box(792, 612) == "Letter"
    assert _paper_from_box(595, 842) == "A4"
    assert _paper_from_box(612, 1008) == "Legal"
    assert _paper_from_box(1200, 1600) == "Letter"  # unmapped pages fall back safely


def test_cache_eviction_keeps_under_cap(tmp_path):
    import os
    import time as _time

    from portal.library import Library

    folder = tmp_path / "files"
    folder.mkdir()
    now = _time.time()
    for index in range(5):
        path = folder / f"{index}.bin"
        path.write_bytes(b"x" * 1024)
        os.utime(path, (now - (10 - index), now - (10 - index)))
    Library._evict(str(folder), 0.003)  # ~3 KB
    total = sum(os.path.getsize(os.path.join(str(folder), name)) for name in os.listdir(folder))
    assert total <= 3072
    assert len(os.listdir(folder)) < 5


def test_multi_source_sync_query_and_remove(tmp_path, monkeypatch):
    import os

    from portal import config as config_mod
    from portal.db import DB
    from portal.sources import drive as drive_source
    from portal.sources import dropbox as dropbox_source

    cfg = config_mod.new_config()
    cfg["sources"] = [
        {"id": "drive", "type": "drive", "enabled": True,
         "label": "Fall 2026 - Common Core", "folder_id": "folder-a"},
        {"id": "drive-second", "type": "drive", "enabled": True,
         "label": "Regents Prep", "folder_id": "folder-b"},
        {"id": "dropbox", "type": "dropbox", "enabled": True,
         "label": "SHSAT Weekly", "url": "https://www.dropbox.com/scl/fo/a/b?rlkey=k"},
    ]
    base = tmp_path
    cache = base / "data" / "cache"
    cache.mkdir(parents=True)
    db = DB(str(base / "data" / "library.db"))
    library = Library(cfg, db, str(base))

    def fake_crawl(_config, source, on_progress=None):
        source_id = source["id"]
        files = [{
            "id": source_id + ":file1",
            "remote_id": "file1",
            "folder_path": source["label"] + " / Week 1",
            "folder_name": "Week 1",
            "name": f"{source['label']}.pdf",
            "ext": ".pdf",
            "size": 10,
            "modified": "2026-12-01",
            "mime": "application/pdf",
            "printable": True,
            "why": None,
            "rel_path": f"files/{source_id}/file1.pdf",
        }]
        folders = [{
            "id": source_id + ":folder-a",
            "path": source["label"],
            "parent_path": "",
            "name": source["label"],
            "depth": 0,
            "modified": "",
        }, {
            "id": source_id + ":folder-week1",
            "path": source["label"] + " / Week 1",
            "parent_path": source["label"],
            "name": "Week 1",
            "depth": 1,
            "modified": "",
        }]
        return files, folders, []

    def fake_dropbox(_config, cache_root, source):
        source_id = source["id"]
        root = os.path.join(cache_root, "dropbox", source_id, "20261201-000000")
        os.makedirs(root, exist_ok=True)
        with open(os.path.join(root, "weekly.pdf"), "wb") as fh:
            fh.write(b"%PDF-1.4")
        return {
            "root": root,
            "label": source["label"],
            "files": [{
                "id": source_id + ":abc",
                "remote_id": "abc",
                "folder_path": source["label"] + " / Past",
                "folder_name": "Past",
                "name": "weekly.pdf",
                "ext": ".pdf",
                "size": 8,
                "modified": "2026-12-01",
                "mime": "application/pdf",
                "printable": True,
                "why": None,
                "rel_path": "Past/weekly.pdf",
            }],
        }

    monkeypatch.setattr(drive_source, "crawl", fake_crawl)
    monkeypatch.setattr(dropbox_source, "sync", fake_dropbox)

    result = library.sync_all(force=True)
    assert set(result) == {"drive", "drive-second", "dropbox"}

    all_data = library.query(source="all")
    names = sorted(item["name"] for item in all_data["files"])
    assert names == ["Fall 2026 - Common Core.pdf", "Regents Prep.pdf", "weekly.pdf"]
    labels = {item["source"]: item["source_label"] for item in all_data["files"]}
    assert labels["drive-second"] == "Regents Prep"

    only_second = library.query(source="drive-second")
    assert [item["name"] for item in only_second["files"]] == ["Regents Prep.pdf"]
    assert {folder["source"] for folder in only_second["folders"]} == {"drive-second"}

    dropbox_row = db.get_file_by_remote("dropbox", "abc")
    assert library._abs_path(dropbox_row).endswith("Past/weekly.pdf")

    library.remove_source("drive-second")
    remaining = library.query(source="all")
    assert not any(item["source"] == "drive-second" for item in remaining["files"])
    assert db.all_files(["drive-second"]) == []
    assert not (cache / "files" / "drive-second").exists()


def test_legacy_dropbox_root_is_adopted(tmp_path):
    from portal import config as config_mod
    from portal.db import DB

    cfg = config_mod.new_config()
    base = tmp_path
    db = DB(str(base / "data" / "library.db"))
    db.set_setting("dropbox_root", "data/cache/dropbox/20260101-000000")
    library = Library(cfg, db, str(base))
    assert library.dropbox_roots["dropbox"] == "data/cache/dropbox/20260101-000000"
