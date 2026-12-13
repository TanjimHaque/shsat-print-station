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
