"""가상의 파일만 만들어 이동, 중단, 복구 및 개인정보 보호를 검증합니다."""

import csv
import os
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from organizer import DEFAULT_OUTPUT_FOLDER as OUTPUT
from organizer import (
    MoveInterrupted,
    PlanError,
    apply_move_plans,
    build_move_plans,
    list_recoveries,
    plans_to_rows,
    preview_recovery,
    undo_moves,
)


def sample(folder: Path, name: str, data: bytes = b"sample") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(data)
    return path


def test_scan_and_dry_run_do_not_create_or_change_files(tmp_path: Path) -> None:
    source = sample(tmp_path, "20261231 공문.txt")
    original = source.stat()
    plans = build_move_plans(tmp_path)
    assert plans[0].date_token == "2026-12-31"
    assert apply_move_plans(iter(plans), dry_run=True) == plans
    assert list(tmp_path.iterdir()) == [source]
    assert source.stat().st_mtime_ns == original.st_mtime_ns
    assert source.read_bytes() == b"sample"


@pytest.mark.parametrize(
    "output",
    [
        "",
        ".",
        "..",
        "../escape",
        "/absolute",
        "C:\\elsewhere",
        "a/b",
        "a\\b",
        "CON",
        "x:stream",
        "x.",
    ],
)
def test_rejects_unsafe_output_names(tmp_path: Path, output: str) -> None:
    sample(tmp_path, "a.txt")
    with pytest.raises(PlanError):
        build_move_plans(tmp_path, output)


def test_symlinks_never_lead_to_other_folders(tmp_path: Path) -> None:
    external = sample(tmp_path / "elsewhere", "a.txt")
    folder = tmp_path / "inbox"
    source = sample(folder, "b.txt")
    try:
        (folder / "alias").symlink_to(external)
    except OSError:
        pytest.skip("Cannot create test symlinks on this filesystem")
    plans = build_move_plans(folder)
    assert [p.source for p in plans] == [source]
    (folder / OUTPUT).mkdir()
    (folder / OUTPUT / "99_기타").symlink_to(external.parent, target_is_directory=True)
    with pytest.raises(PlanError):
        apply_move_plans(plans)
    assert list(external.parent.iterdir()) == [external]
    assert source.exists()


@pytest.mark.parametrize(
    "change", ["modified", "added", "collision", "forged", "missing", "repeated"]
)
def test_stale_or_invalid_batch_never_moves_the_first_file(
    tmp_path: Path, change: str
) -> None:
    first = sample(tmp_path, "a.txt", b"first")
    second = sample(tmp_path, "b.txt", b"second")
    plans = build_move_plans(tmp_path)
    if change == "modified":
        original = second.stat()
        second.write_bytes(b"SECOND")
        os.utime(second, ns=(original.st_atime_ns, original.st_mtime_ns))
    elif change == "added":
        sample(tmp_path, "c.txt")
    elif change == "collision":
        sample(plans[1].destination.parent, second.name)
    elif change == "forged":
        plans[1] = replace(plans[1], destination=tmp_path / "out.txt")
    elif change == "missing":
        second.unlink()
    else:
        plans.append(plans[1])
    with pytest.raises(PlanError):
        apply_move_plans(plans)
    assert first.read_bytes() == b"first"
    assert not plans[0].destination.exists()
    assert not list_recoveries(tmp_path)


def test_duplicate_bytes_are_retained_and_suffixes_reserved_in_preview(
    tmp_path: Path,
) -> None:
    target = tmp_path / OUTPUT / "99_기타" / "날짜없음"
    existing = sample(target, "x.txt", b"old")
    sample(tmp_path, "x.txt", b"new")
    sample(tmp_path, "x (1).txt", b"other")
    same_batch = sample(tmp_path, "z.txt", b"new")
    same_output = sample(tmp_path, "공문.txt", b"old")
    plans = build_move_plans(tmp_path)
    assert [p.destination.name for p in plans if not p.duplicate] == [
        "x (1).txt",
        "x (2).txt",
    ]
    assert all(
        "중복" in p.duplicate for p in plans if p.source in {same_batch, same_output}
    )
    applied = apply_move_plans(plans)
    assert [p.destination.read_bytes() for p in applied] == [b"other", b"new"]
    assert existing.read_bytes() == same_output.read_bytes() == b"old"
    assert same_batch.read_bytes() == b"new"
    assert apply_move_plans(build_move_plans(tmp_path)) == []
    (run,) = list_recoveries(tmp_path)
    assert len(undo_moves(tmp_path, OUTPUT, run)) == 2
    assert existing.read_bytes() == b"old"
    assert (tmp_path / "x.txt").read_bytes() == b"new"
    assert undo_moves(tmp_path, OUTPUT, run) == []
    assert list_recoveries(tmp_path) == []


def test_reports_hide_identifiers_and_journal_is_local(tmp_path: Path) -> None:
    source = sample(tmp_path, "=TEST,예산.txt")
    plans = build_move_plans(tmp_path)
    report = str(plans_to_rows(plans))
    assert plans[0].stamp
    for private in ("TEST", str(tmp_path), plans[0].stamp.sha256):
        assert private not in report
    apply_move_plans(plans)
    (run,) = list_recoveries(tmp_path)
    log = tmp_path / OUTPUT / run / "undo.csv"
    assert str(tmp_path) not in log.read_text(encoding="utf-8-sig")
    with log.open(encoding="utf-8-sig", newline="") as stream:
        (row,) = csv.DictReader(stream)
    assert row["source"] == "./" + source.name
    assert row["destination"].startswith("./" + OUTPUT + "/")
    if os.name == "posix":
        assert log.stat().st_mode & 0o077 == 0
        assert log.parent.stat().st_mode & 0o077 == 0
    undo_moves(tmp_path, OUTPUT, run)
    assert source.read_bytes() == b"sample"


def test_cannot_move_without_a_journal(tmp_path: Path) -> None:
    source = sample(tmp_path, "a.txt")
    with (
        patch("organizer.write_undo_log", side_effect=PermissionError),
        pytest.raises(PermissionError),
    ):
        apply_move_plans(build_move_plans(tmp_path))
    assert source.read_bytes() == b"sample"
    assert list_recoveries(tmp_path) == []


def test_late_arrival_never_overwritten_and_partial_batch_can_be_recovered(
    tmp_path: Path,
) -> None:
    for name in ("a", "b", "c"):
        sample(tmp_path, name, name.encode())
    plans = build_move_plans(tmp_path)
    original_link = os.link

    def conflict(source: Path, destination: Path, **kwargs: bool) -> None:
        if source == plans[1].source:
            destination.write_bytes(b"late")
        original_link(source, destination, **kwargs)

    with (
        patch("organizer.os.link", side_effect=conflict),
        pytest.raises(MoveInterrupted) as error,
    ):
        apply_move_plans(plans)
    assert error.value.completed == 1
    assert not plans[0].source.exists()
    assert plans[1].destination.read_bytes() == b"late"
    assert plans[2].source.exists()
    (run,) = list_recoveries(tmp_path)
    assert len(preview_recovery(tmp_path, OUTPUT, run)) == 2
    undo_moves(tmp_path, OUTPUT, run)
    assert [p.source.read_bytes() for p in plans] == [b"a", b"b", b"c"]
    assert plans[1].destination.read_bytes() == b"late"


def test_interruption_between_link_and_unlink_is_recoverable(tmp_path: Path) -> None:
    source = sample(tmp_path, "a.txt")
    plans = build_move_plans(tmp_path)
    with (
        patch.object(Path, "unlink", side_effect=PermissionError),
        pytest.raises(MoveInterrupted),
    ):
        apply_move_plans(plans)
    assert source.samefile(plans[0].destination)
    (run,) = list_recoveries(tmp_path)
    assert undo_moves(tmp_path, OUTPUT, run)[0].status == "복구 완료"
    assert source.read_bytes() == b"sample"
    assert not plans[0].destination.exists()


def test_recovery_skips_conflicts_changes_missing_and_retries_safe_items(
    tmp_path: Path,
) -> None:
    for name in ("a", "b", "c", "d"):
        sample(tmp_path, name, name.encode())
    a, b, c, d = apply_move_plans(build_move_plans(tmp_path))
    (run,) = list_recoveries(tmp_path)
    a.source.write_bytes(b"new")
    b.destination.write_bytes(b"edited")
    c.destination.rename(tmp_path / ".aside")
    results = undo_moves(tmp_path, OUTPUT, run)
    assert {r.status for r in results} == {
        "원래 위치에 다른 파일이 있음",
        "이동 파일 변경됨",
        "이동 파일 없음",
        "복구 완료",
    }
    assert a.source.read_bytes() == b"new"
    assert a.destination.read_bytes() == b"a"
    assert b.destination.read_bytes() == b"edited"
    assert d.source.read_bytes() == b"d"
    a.source.rename(tmp_path / "keep")
    (tmp_path / ".aside").rename(c.destination)
    assert len(undo_moves(tmp_path, OUTPUT, run)) == 3
    assert a.source.read_bytes() == b"a"
    assert c.source.read_bytes() == b"c"
    assert len(preview_recovery(tmp_path, OUTPUT, run)) == 1


@pytest.mark.parametrize("replacement", ["../escape", "./other", "./a"])
def test_recovery_rejects_corrupt_log_before_any_changes(
    tmp_path: Path, replacement: str
) -> None:
    source = sample(tmp_path, "a")
    (move,) = apply_move_plans(build_move_plans(tmp_path))
    (run,) = list_recoveries(tmp_path)
    log = tmp_path / OUTPUT / run / "undo.csv"
    data = log.read_bytes().replace(b"./a,", replacement.encode() + b",")
    log.write_bytes(data + b"\n" if replacement == "./a" else data)
    with pytest.raises(PlanError):
        undo_moves(tmp_path, OUTPUT, run)
    assert not source.exists()
    assert move.destination.read_bytes() == b"sample"


def test_concurrent_undo_cannot_remove_link_during_apply(tmp_path: Path) -> None:
    source = sample(tmp_path, "practice.txt")
    original_link = os.link

    def concurrent_undo(src: Path, dst: Path, **kwargs: bool) -> None:
        original_link(src, dst, **kwargs)
        (run,) = list_recoveries(tmp_path)
        with pytest.raises(PlanError, match="작업이 진행 중"):
            undo_moves(tmp_path, OUTPUT, run)

    with patch("organizer.os.link", side_effect=concurrent_undo):
        (moved,) = apply_move_plans(build_move_plans(tmp_path))
    assert moved.destination.read_bytes() == b"sample"
    (run,) = list_recoveries(tmp_path)
    undo_moves(tmp_path, OUTPUT, run)
    assert source.read_bytes() == b"sample"


def test_undo_confirmation_only_applies_to_reviewed_snapshot(tmp_path: Path) -> None:
    source = sample(tmp_path, "a.txt")
    (moved,) = apply_move_plans(build_move_plans(tmp_path))
    (run,) = list_recoveries(tmp_path)
    source.write_bytes(b"other")
    reviewed = preview_recovery(tmp_path, OUTPUT, run)
    source.rename(tmp_path / "other.txt")
    with pytest.raises(PlanError, match="복구 대상이 바뀌었습니다"):
        undo_moves(tmp_path, OUTPUT, run, reviewed=reviewed)
    assert moved.destination.read_bytes() == b"sample"
    assert not source.exists()


def test_recovery_rejects_rewritten_digest_with_escaping_path(tmp_path: Path) -> None:
    import hashlib

    source = sample(tmp_path, "example.txt")
    (moved,) = apply_move_plans(build_move_plans(tmp_path))
    (run,) = list_recoveries(tmp_path)
    journal = tmp_path / OUTPUT / run
    log = journal / "undo.csv"
    data = log.read_bytes().replace(b"./example.txt,", b"./../outside.txt,")
    log.write_bytes(data)
    (journal / "checksum").write_text(
        hashlib.sha256(data).hexdigest(), encoding="ascii"
    )
    with pytest.raises(PlanError):
        undo_moves(tmp_path, OUTPUT, run)
    assert not source.exists()
    assert moved.destination.read_bytes() == b"sample"
