"""Portable filesystem models. All real I/O stays under pytest's tmp_path."""

import csv
import errno
import hashlib
import stat
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from organizer import DEFAULT_OUTPUT_FOLDER as OUTPUT
from organizer import (
    MoveInterrupted,
    PlanError,
    apply_move_plans,
    build_move_plans,
    fingerprint,
    list_recoveries,
    make_unique_destination,
    preview_recovery,
    undo_moves,
)


@pytest.mark.parametrize(
    "name",
    [
        "LPT2.csv",
        "aux",
        "NUL.txt",
        "COM¹",
        r"\\host\share",
        "D:folder",
        "end ",
        "end.",
        'bad"',
        "bad*",
        "bad?",
        "bad|",
        "bad<",
        "bad>",
        "bad\t",
    ],
)
def test_windows_unsafe_output_blocked_before_creation(
    tmp_path: Path, name: str
) -> None:
    with pytest.raises(PlanError):
        build_move_plans(tmp_path, name)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("junction", [True, False])
def test_windows_junction_and_different_volume_are_blocked(
    tmp_path: Path, junction: bool
) -> None:
    source = tmp_path / "연습.txt"
    source.write_bytes(b"safe")
    device = tmp_path.stat().st_dev
    # Model a real-looking directory with a junction flag or another st_dev.
    info = SimpleNamespace(
        st_mode=stat.S_IFDIR,
        st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT if junction else 0,
        st_dev=device if junction else device + 1,
    )
    real_lstat = Path.lstat
    with (
        patch.object(
            Path, "lstat", lambda p: info if p == tmp_path / OUTPUT else real_lstat(p)
        ),
        pytest.raises(PlanError, match="다른 드라이브"),
    ):
        build_move_plans(tmp_path)
    assert source.read_bytes() == b"safe"
    assert not (tmp_path / OUTPUT).exists()


def test_case_and_normalization_collision_reserved_before_any_move(
    tmp_path: Path,
) -> None:
    target = tmp_path / unicodedata.normalize("NFD", "가상_A.TXT")
    reserved = {unicodedata.normalize("NFC", str(tmp_path / "가상_a.txt")).casefold()}
    assert make_unique_destination(target, reserved) == target.with_name(
        unicodedata.normalize("NFD", "가상_A (1).TXT")
    )


@pytest.mark.parametrize(
    "failure",
    [
        OSError(errno.EXDEV, "volume"),
        OSError(errno.ENOTSUP, "filesystem"),
        PermissionError("sharing violation"),
        NotImplementedError("link option"),
    ],
)
def test_unavailable_hardlink_never_falls_back_to_copy(
    tmp_path: Path, failure: Exception
) -> None:
    source = tmp_path / "2026년3월2일.txt"
    source.write_bytes(b"sample")
    plans = build_move_plans(tmp_path)
    with (
        patch("organizer.os.link", side_effect=failure),
        pytest.raises(MoveInterrupted) as err,
    ):
        apply_move_plans(plans)
    assert err.value.completed == 0
    assert source.read_bytes() == b"sample" and not plans[0].destination.exists()
    (run,) = list_recoveries(tmp_path)
    assert undo_moves(tmp_path, OUTPUT, run)[0].status == "이미 원래 위치에 있음"
    assert not list_recoveries(tmp_path)


def test_failed_restore_link_keeps_destination_and_pending_marker(
    tmp_path: Path,
) -> None:
    source = tmp_path / "2026년3월2일.txt"
    source.write_bytes(b"sample")
    (move,) = apply_move_plans(build_move_plans(tmp_path))
    (run,) = list_recoveries(tmp_path)
    with patch("organizer.os.link", side_effect=NotImplementedError):
        assert "복구 중단" in undo_moves(tmp_path, OUTPUT, run)[0].status
    assert list_recoveries(tmp_path) == [run]
    assert not source.exists() and move.destination.read_bytes() == b"sample"
    assert undo_moves(tmp_path, OUTPUT, run)[0].status == "복구 완료"
    assert source.read_bytes() == b"sample"


@pytest.mark.parametrize(
    ("name", "token"),
    [
        ("2026-02-29.txt", "2026-02-29"),
        ("2026-13-03.txt", "2026-01-03"),
        ("2026년 3월 2일.txt", "날짜없음"),
        ("19991231.txt", "날짜없음"),
        ("20260302_20260402.txt", "2026-03-02"),
        (unicodedata.normalize("NFD", "공문.txt"), "날짜없음"),
    ],
)
def test_original_journal_uses_only_the_original_rules(
    tmp_path: Path, name: str, token: str
) -> None:
    destination = tmp_path / OUTPUT / "99_기타" / token / name
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"legacy")
    stamp = fingerprint(destination)
    run = ".butler-20261231-010203-abcdef123456"
    journal = tmp_path / OUTPUT / run
    journal.mkdir()
    log = journal / "undo.csv"
    with log.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "source",
                "destination",
                "category",
                "date_token",
                "reason",
                "device",
                "inode",
                "size",
                "mtime_ns",
                "sha256",
            ]
        )
        writer.writerow(
            [
                f"./{name}",
                f"./{OUTPUT}/99_기타/{token}/{name}",
                "99_기타",
                token,
                "일치 키워드 없음",
                stamp.device,
                stamp.inode,
                stamp.size,
                stamp.mtime_ns,
                stamp.sha256,
            ]
        )
    (journal / "checksum").write_text(
        hashlib.sha256(log.read_bytes()).hexdigest(), encoding="ascii"
    )
    (journal / "pending-0").touch()
    items = preview_recovery(tmp_path, OUTPUT, run)
    assert items[0].status == "복구 가능"
    undo_moves(tmp_path, OUTPUT, run, reviewed=items)
    assert (tmp_path / name).read_bytes() == b"legacy"
    assert not destination.exists() and list_recoveries(tmp_path) == []


@pytest.mark.parametrize("change", ["bad_version", "use_old_rule"])
def test_current_journal_does_not_accept_legacy_date_or_unknown_version(
    tmp_path: Path, change: str
) -> None:
    source = tmp_path / "2026-02-29.txt"
    source.write_bytes(b"new")
    (move,) = apply_move_plans(build_move_plans(tmp_path))
    (run,) = list_recoveries(tmp_path)
    journal = tmp_path / OUTPUT / run
    log = journal / "undo.csv"
    with log.open(encoding="utf-8-sig", newline="") as stream:
        header, row = csv.reader(stream)
    if change == "bad_version":
        row[header.index("rules_version")] = "99"
    else:
        row[1] = row[1].replace("날짜없음", "2026-02-29")
        row[3] = "2026-02-29"
    with log.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows((header, row))
    (journal / "checksum").write_text(
        hashlib.sha256(log.read_bytes()).hexdigest(), encoding="ascii"
    )
    with pytest.raises(PlanError):
        undo_moves(tmp_path, OUTPUT, run)
    assert move.destination.read_bytes() == b"new" and not source.exists()
