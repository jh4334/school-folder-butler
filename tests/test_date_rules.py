import unicodedata
from pathlib import Path

import pytest

from date_rules import NO_DATE, DateResult, recognize_date
from organizer import (
    DEFAULT_OUTPUT_FOLDER,
    apply_move_plans,
    build_move_plans,
    list_recoveries,
    plans_to_rows,
    undo_moves,
)


@pytest.mark.parametrize(
    ("example", "expected", "confidence"),
    [
        ("1999. 12. 31.", "1999-12-31", "높음"),
        ("1900년 1월 1일", "1900-01-01", "높음"),
        ("2000년2월29일", "2000-02-29", "높음"),
        ("20991231", "2099-12-31", "보통"),
        ("2026 3 2", "2026-03-02", "높음"),
        ("2026_03_02", "2026-03-02", "높음"),
        ("2026.03.02 (20260302)", "2026-03-02", "높음"),
        ("20260302_접수일_2026년 3월 2일", "2026-03-02", "높음"),
        ("2026년 3월 2일(월)", "2026-03-02", "높음"),
    ],
)
def test_supported_dates(example: str, expected: str, confidence: str) -> None:
    decision = recognize_date(f"공문_{example}_가상.hwp")
    assert (decision.token, decision.confidence) == (expected, confidence)


@pytest.mark.parametrize(
    "example",
    [
        "2026-02-29",
        "1900년 2월 29일",
        "20260230",
        "2026-13-03",
        "2026.3.00",
        "2026-00-01",
        "2026_01_32",
        "2026-04-31",
    ],
)
def test_invalid_dates_do_not_match_a_shorter_prefix(example: str) -> None:
    assert recognize_date(example) == DateResult(NO_DATE, "낮음", "달력에 없는 날짜")


@pytest.mark.parametrize(
    "example",
    [
        "2026",
        "2026학년도 3월 2일",
        "2026년 3월",
        "3월 2일",
        "2026.03",
        "2026111",
        "202612",
        "26.3.2",
        "26년 3월 2일",
        "260302",
        "2026-3.2",
        "202603-02",
        "2026-0302",
        "2026-03-022",
        "12026-03-02",
        "920260302",
        "20260302123000",
        "번호 20260302",
        "코드_20260302",
        "학번20260302",
        "ID-20260302",
        "ABC20260302Z",
        "v2026.3.2",
        "2026-3-2반",
        "18991231",
        "2100-03-02",
        "2026년 3월 2차",
        "2026-03-02~03",
        "2026.3.2. - 3.5.",
        "2026-03-02-03-05",
        "2026년 3월 2일 ～ 5일",
        "2026-03-02_2026-03-03",
        "2026-03-02_2026년 2월 29일",
        "2026-02-29_20260302",
    ],
)
def test_uncertain_dates_are_not_guessed(example: str) -> None:
    result = recognize_date(f"가상_{example}.pdf")
    assert result.token == NO_DATE
    assert result.confidence == "낮음"
    assert result.evidence and example not in result.evidence


def test_multiple_or_missing_dates_are_explained_separately() -> None:
    assert recognize_date("회의록.docx") == DateResult(
        NO_DATE, "판단 불가", "날짜 표기 없음"
    )
    for dates in ("20260302_2026년3월3일", "2026년3월3일_20260302"):
        assert recognize_date(dates).evidence == "서로 다른 날짜가 여러 개"


def test_reports_only_include_safe_labels(tmp_path: Path) -> None:
    secret = "=비공개_"
    for name in ("번호20260302", "2026년2월29일", "20260302_20260303", "2026년3월2일"):
        (tmp_path / f"{secret}{name}.txt").write_bytes(name.encode())
    plans = build_move_plans(tmp_path)
    rows = plans_to_rows(plans)
    assert {row["날짜 근거"] for row in rows} == {
        "번호 또는 버전으로 보이는 표기",
        "달력에 없는 날짜",
        "서로 다른 날짜가 여러 개",
        "한글 연월일",
    }
    for value in (secret, "20260302", "2026년", str(tmp_path)):
        assert value not in str(rows)
    assert sum(p.date_token == NO_DATE for p in plans) == 3
    assert all(p.date_token == p.destination.parent.name for p in plans)


def test_new_century_dates_are_checked_for_duplicates_and_recovered(
    tmp_path: Path,
) -> None:
    source = tmp_path / "공문_1999.12.31.txt"
    source.write_bytes(b"archive")
    (move,) = apply_move_plans(build_move_plans(tmp_path))
    assert move.destination.parent.name == "1999-12-31"
    alias = tmp_path / "가상복사본.txt"
    alias.write_bytes(b"archive")
    (copy,) = build_move_plans(tmp_path)
    assert copy.duplicate == "기존 정리 파일과 중복"
    (run,) = list_recoveries(tmp_path)
    undo_moves(tmp_path, DEFAULT_OUTPUT_FOLDER, run)
    assert source.read_bytes() == alias.read_bytes() == b"archive"


def test_mac_decomposed_korean_is_recognized_without_renaming(tmp_path: Path) -> None:
    name = unicodedata.normalize("NFD", "공문_2024년2월29일.txt")
    source = tmp_path / name
    source.write_bytes(b"sample")
    (move,) = apply_move_plans(build_move_plans(tmp_path))
    assert (move.category, move.date_token) == ("02_공문", "2024-02-29")
    assert move.destination.name == name
    (run,) = list_recoveries(tmp_path)
    undo_moves(tmp_path, DEFAULT_OUTPUT_FOLDER, run)
    assert source.read_bytes() == b"sample"
