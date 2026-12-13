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
