import os
import zipfile

from portal import config as config_mod
from portal.sources import dropbox as dropbox_source


def _make_zip(path, entries):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


def _config():
    cfg = config_mod.new_config()
    source = config_mod.source_by_id(cfg, "dropbox")
    source["label"] = "SHSAT Weekly"
    source["url"] = "https://www.dropbox.com/scl/fo/abc?dl=0&rlkey=xyz"
    return cfg, source


def test_sync_extracts_and_indexes(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    zip_path = tmp_path / "folder.zip"
    _make_zip(
        zip_path,
        {
            "SHSAT_26_12_12_CW.pdf": b"%PDF-1.4 a",
            "Past/Archived/old.pdf": b"%PDF-1.4 b",
            "Workshop/notes.txt": b"hello",
            "__MACOSX/._junk.pdf": b"junk",
            ".DS_Store": b"junk",
        },
    )

    def fake_download(url, dest, max_bytes, timeout=0):
        assert "dl=1" in url
        with open(zip_path, "rb") as src, open(dest, "wb") as dst:
            dst.write(src.read())
        return os.path.getsize(dest)

    monkeypatch.setattr(dropbox_source.net, "download", fake_download)
    cfg, source = _config()
    result = dropbox_source.sync(cfg, str(cache), source)
    names = sorted(f["name"] for f in result["files"])
    assert names == ["SHSAT_26_12_12_CW.pdf", "notes.txt", "old.pdf"]
    txt = [f for f in result["files"] if f["name"] == "notes.txt"][0]
    assert txt["printable"] is False
    deep = [f for f in result["files"] if f["name"] == "old.pdf"][0]
    assert deep["folder_path"] == "SHSAT Weekly / Past / Archived"
    assert deep["rel_path"] == os.path.join("Past", "Archived", "old.pdf")

    folders = dropbox_source.build_folders(result["files"], "SHSAT Weekly", source["id"])
    paths = {f["path"] for f in folders}
    assert "SHSAT Weekly" in paths
    assert "SHSAT Weekly / Past / Archived" in paths
    assert "SHSAT Weekly / Workshop" in paths


def test_zip_slip_is_rejected(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    zip_path = tmp_path / "evil.zip"
    _make_zip(zip_path, {"../escaped.pdf": b"%PDF-1.4", "ok.pdf": b"%PDF-1.4 ok"})

    monkeypatch.setattr(
        dropbox_source.net,
        "download",
        lambda url, dest, max_bytes, timeout=0: _copy(zip_path, dest),
    )
    cfg, source = _config()
    result = dropbox_source.sync(cfg, str(cache), source)
    assert (tmp_path / "escaped.pdf").exists() is False
    assert any(f["name"] == "ok.pdf" for f in result["files"])


def test_non_zip_response_raises(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    bad = tmp_path / "bad.bin"
    bad.write_bytes(b"<html>expired</html>")

    monkeypatch.setattr(
        dropbox_source.net,
        "download",
        lambda url, dest, max_bytes, timeout=0: _copy(bad, dest),
    )
    try:
        cfg, source = _config()
        dropbox_source.sync(cfg, str(cache), source)
    except ValueError as exc:
        assert "zip" in str(exc).lower()
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def _copy(src, dest):
    with open(src, "rb") as a, open(dest, "wb") as b:
        b.write(a.read())
    return os.path.getsize(dest)
