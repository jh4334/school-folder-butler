"""Deterministic filenames and answers, independent of the recognition rules."""

from calendar import monthrange
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from unicodedata import normalize

from organizer import extract_date_token


def days(year: int) -> Iterator[date]:
    current = date(year, 1, 1)
    while current.year == year:
        yield current
        current += timedelta(days=1)


def cases() -> Iterator[tuple[str, str, str]]:
    for day in days(2026):
        expected = day.isoformat()
        yield "dash", f"{expected}_공문.hwp", expected
        yield "compact", f"안내장_{day:%Y%m%d}.pdf", expected
        yield "dots", f"회의록_{day.year}.{day.month}.{day.day}.docx", expected
    for day in days(2024):
        yield (
            "korean",
            f"평가_{day.year}년 {day.month}월 {day.day}일.xlsx",
            day.isoformat(),
        )
    for day in days(2026):
        yield "id", f"접수번호_7{day:%Y%m%d}8.pdf", "날짜없음"
        tomorrow = day + timedelta(days=1)
        yield "range", f"{day}~{tomorrow}_계획.hwp", "날짜없음"
    for month in range(1, 13):
        last = monthrange(2026, month)[1]
        yield "invalid", f"예산_2026-{month:02d}-{last + 1:02d}.txt", "날짜없음"


def test_filename_matrix() -> None:
    inputs = list(cases())
    assert sum(k in ("dash", "compact", "dots") for k, _, _ in inputs) == 1095
    assert len({name for _, name, _ in inputs}) == len(inputs) == 2203
    errors = [
        (name, expected, actual)
        for _, name, expected in inputs
        if (actual := extract_date_token(name)) != expected
    ]
    assert not errors, (len(errors), errors[:5])


def test_1095_files_round_trip(tmp_path: Path) -> None:
    # The comparison CLI below only needs extract_date_token from older revisions.
    from organizer import (
        DEFAULT_OUTPUT_FOLDER,
        apply_move_plans,
        build_move_plans,
        list_recoveries,
        preview_recovery,
        undo_moves,
    )

    targets = {
        name: expected
        for group, name, expected in cases()
        if group in ("compact", "dash", "dots")
    }
    for name in targets:
        (tmp_path / name).write_bytes(name.encode())
    originals = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    plans = build_move_plans(tmp_path)
    assert len(plans) == len(targets) == 1095
    assert not (tmp_path / DEFAULT_OUTPUT_FOLDER).exists()
    for plan in plans:
        assert (
            plan.date_token
            == plan.destination.parent.name
            == targets[normalize("NFC", plan.source.name)]
        )
    moved = apply_move_plans(plans)
    assert len(moved) == 1095
    for plan in moved:
        assert not plan.source.exists()
        assert plan.destination.read_bytes() == originals[plan.source.name]
    (run,) = list_recoveries(tmp_path)
    items = preview_recovery(tmp_path, DEFAULT_OUTPUT_FOLDER, run)
    assert len(items) == 1095 and all(item.status == "복구 가능" for item in items)
    results = undo_moves(tmp_path, DEFAULT_OUTPUT_FOLDER, run, reviewed=items)
    assert len(results) == 1095 and all(item.status == "복구 완료" for item in results)
    assert not list_recoveries(tmp_path)
    for plan in moved:
        assert not plan.destination.exists()
        assert plan.source.read_bytes() == originals[plan.source.name]


if __name__ == "__main__":
    # Set PYTHONPATH to the directory containing the revision under test.
    from collections import Counter

    counts: Counter[tuple[str, str]] = Counter()
    for group, name, expected in cases():
        actual = extract_date_token(name)
        if actual == expected:
            result = "correct"
        elif actual == "날짜없음":
            result = "missed"
        elif expected == "날짜없음":
            result = "false_positive"
        else:
            result = "wrong_day"
        counts[group, result] += 1
    for key, value in sorted(counts.items()):
        print(*key, value)
