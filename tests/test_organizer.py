from pathlib import Path

from organizer import (
    CATEGORY_RULES,
    MovePlan,
    build_move_plans,
    categorize_file,
    extract_date_token,
    make_unique_destination,
)


def test_categorize_korean_school_documents() -> None:
    assert categorize_file("2026_가정통신문_수학여행.pdf") == "01_가정통신문"
    assert categorize_file("교육청 공문 접수.hwp") == "02_공문"
    assert categorize_file("예산 지출 품의서.xlsx") == "03_예산_지출"
    assert categorize_file("학년협의회 회의록.docx") == "04_회의록"
    assert categorize_file("중간고사 평가 계획.hwp") == "05_평가"
    assert categorize_file("학생 상담 기록.pdf") == "06_학생_생활"
    assert categorize_file("랜덤파일.txt") == "99_기타"


def test_extract_date_token_from_common_filename_formats() -> None:
    assert extract_date_token("2026-03-02_업무분장.xlsx") == "2026-03-02"
    assert extract_date_token("20260302 가정통신문.pdf") == "2026-03-02"
    assert extract_date_token("회의록_2026.3.2.docx") == "2026-03-02"
    assert extract_date_token("날짜없음.pdf") == "날짜없음"


def test_make_unique_destination_adds_suffix_when_file_exists(tmp_path: Path) -> None:
    dest = tmp_path / "01_가정통신문" / "2026-03-02_가정통신문.pdf"
    dest.parent.mkdir()
    dest.write_text("existing", encoding="utf-8")

    unique = make_unique_destination(dest)

    assert unique.name == "2026-03-02_가정통신문 (1).pdf"


def test_build_move_plans_skips_directories_and_hidden_files(tmp_path: Path) -> None:
    (tmp_path / "20260302 가정통신문.pdf").write_text("x", encoding="utf-8")
    (tmp_path / ".DS_Store").write_text("x", encoding="utf-8")
    (tmp_path / "nested").mkdir()

    plans = build_move_plans(tmp_path)

    assert plans == [
        MovePlan(
            source=tmp_path / "20260302 가정통신문.pdf",
            destination=tmp_path
            / "정리완료"
            / "01_가정통신문"
            / "2026-03-02"
            / "20260302 가정통신문.pdf",
            category="01_가정통신문",
            date_token="2026-03-02",
            reason="키워드: 가정통신문",
        )
    ]


def test_category_rules_are_ordered_and_non_empty() -> None:
    assert CATEGORY_RULES[0].folder == "01_가정통신문"
    assert all(rule.keywords for rule in CATEGORY_RULES)
