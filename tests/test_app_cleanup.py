from macapp import app as launcher


def test_cleanup_downloads_keeps_library_assets(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    (cache / "files").mkdir(parents=True)
    (cache / "files" / "worksheet.pdf").write_bytes(b"%PDF-1.4")
    (cache / "converted").mkdir()
    (cache / "converted" / "worksheet.pdf").write_bytes(b"%PDF-1.4")
    thumbs = cache / "thumbs"
    thumbs.mkdir()
    (thumbs / "keep.png").write_bytes(b"png")
    monkeypatch.setattr(launcher, "CACHE_DIR", cache)

    launcher.cleanup_downloads()

    assert not (cache / "files").exists()
    assert not (cache / "converted").exists()
    assert (cache / "thumbs" / "keep.png").exists()
