from __future__ import annotations

import csv
import hashlib
import os
import re
import stat
import sys
import unicodedata
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from date_rules import recognize_date


@dataclass(frozen=True)
class CategoryRule:
    folder: str
    keywords: tuple[str, ...]


DEFAULT_OUTPUT_FOLDER = "정리완료"


class PlanError(ValueError):
    """A safe, path-free explanation for the user."""


@dataclass(frozen=True)
class FileStamp:
    device: int
    inode: int
    size: int
    mtime_ns: int
    sha256: str


@dataclass(frozen=True)
class MovePlan:
    source: Path
    destination: Path
    category: str
    date_token: str
    reason: str
    output_folder: str = DEFAULT_OUTPUT_FOLDER
    duplicate: str = ""
    stamp: FileStamp | None = field(default=None, compare=False, repr=False)

    @property
    def renamed(self) -> bool:
        return self.source.name != self.destination.name


CATEGORY_RULES: tuple[CategoryRule, ...] = (
    CategoryRule("01_가정통신문", ("가정통신문", "안내장", "통신문", "학부모")),
    CategoryRule("02_공문", ("공문", "교육청", "시행", "접수", "발송")),
    CategoryRule("03_예산_지출", ("예산", "지출", "품의", "정산", "영수증", "구매")),
    CategoryRule("04_회의록", ("회의록", "협의회", "회의", "협의", "위원회")),
    CategoryRule("05_평가", ("평가", "고사", "성적", "채점", "수행평가", "시험")),
    CategoryRule("06_학생_생활", ("학생", "상담", "생활", "출결", "학적", "보건")),
)

# Frozen rules for validating journals written before version 2. A previous
# move may have used a truncated day or a date that is invalid on the calendar.
_LEGACY_DATE = re.compile(
    r"(?P<y>20\d{2})[-_. ]?(?P<m>1[0-2]|0?[1-9])[-_. ]?(?P<d>3[01]|[12]\d|0?[1-9])"
)

IGNORED_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}


def categorize_file(filename: str) -> str:
    return _category(unicodedata.normalize("NFC", filename))[0]


def category_reason(filename: str) -> str:
    return _category(unicodedata.normalize("NFC", filename))[1]


def _category(filename: str) -> tuple[str, str]:
    lowered = filename.lower()
    for rule in CATEGORY_RULES:
        for keyword in rule.keywords:
            if keyword.lower() in lowered:
                return rule.folder, f"키워드: {keyword}"
    return "99_기타", "일치 키워드 없음"


def extract_date_token(filename: str) -> str:
    return recognize_date(filename).token


def _legacy_date_token(filename: str) -> str:
    match = _LEGACY_DATE.search(filename)
    if not match:
        return "날짜없음"
    year, month, day = map(int, match.groups())
    return f"{year:04d}-{month:02d}-{day:02d}"


def check_component(name: str) -> None:
    # Also reject Windows drives, alternate data streams and separators on POSIX.
    if (
        not name
        or name in {".", ".."}
        or name != name.rstrip(" .")
        or any(c in name for c in "/\\:\x00")
        or PureWindowsPath(name).is_reserved()
    ):
        raise PlanError(
            "하위 폴더는 경로나 드라이브 문자가 없는 이름 하나로 지정하세요."
        )


def _is_link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def checked_folder(folder: Path) -> Path:
    folder = Path(folder).expanduser()
    if _is_link(folder.lstat()):
        raise PlanError("바로가기 대신 실제 폴더를 선택하세요.")
    root = folder.resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError
    return root


def checked_directory(root: Path, *parts: str, create: bool = False) -> Path:
    """Walk only real subdirectories on the source filesystem."""
    path = root
    device = root.stat().st_dev
    for part in parts:
        check_component(part)
        path = path / part
        if create:
            path.mkdir(exist_ok=True)
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if _is_link(info) or not stat.S_ISDIR(info.st_mode) or info.st_dev != device:
            raise PlanError(
                "결과 경로에 파일, 연결 폴더 또는 다른 드라이브가 있습니다."
            )
    return path


def fingerprint(path: Path) -> FileStamp:
    before = path.lstat()
    if _is_link(before) or not stat.S_ISREG(before.st_mode):
        raise PlanError("일반 파일만 처리할 수 있습니다.")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise PlanError("읽는 동안 파일이 바뀌었습니다. 다시 스캔하세요.")
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    after = path.lstat()
    if (
        not os.path.samestat(before, after)
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
    ):
        raise PlanError("읽는 동안 파일이 바뀌었습니다. 다시 스캔하세요.")
    return FileStamp(
        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, digest.hexdigest()
    )


def _name_key(path: Path) -> str:
    return unicodedata.normalize("NFC", str(path)).casefold()


def make_unique_destination(
    destination: Path, reserved: set[str] | None = None
) -> Path:
    candidate = destination
    counter = 0
    while os.path.lexists(candidate) or (reserved and _name_key(candidate) in reserved):
        counter += 1
        candidate = destination.with_name(
            f"{destination.stem} ({counter}){destination.suffix}"
        )
    return candidate


def iter_candidate_files(folder: Path) -> Iterable[Path]:
    for path in sorted(folder.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
        if path.name in IGNORED_NAMES or path.name.startswith("."):
            continue
        info = path.lstat()
        if stat.S_ISREG(info.st_mode) and not _is_link(info):
            check_component(path.name)
            yield path


def _existing_hashes(output: Path, sizes: set[int]) -> set[str]:
    """Only read potential duplicates in the managed category/date tree."""
    digests: set[str] = set()
    if not sizes or not output.exists():
        return digests
    for category in [rule.folder for rule in CATEGORY_RULES] + ["99_기타"]:
        directory = checked_directory(output, category)
        if not directory.exists():
            continue
        for date in directory.iterdir():
            if not re.fullmatch(
                r"날짜없음|(?:19|20)\d{2}-\d{2}-\d{2}",
                unicodedata.normalize("NFC", date.name),
            ):
                continue
            checked_directory(directory, date.name)
            for path in iter_candidate_files(date):
                if path.stat().st_size in sizes:
                    digests.add(fingerprint(path).sha256)
    return digests


def build_move_plans(
    folder: Path, output_folder: str = DEFAULT_OUTPUT_FOLDER
) -> list[MovePlan]:
    root = checked_folder(folder)
    # Reject non-portable *new* output names. Existing local journals can
    # still be recovered under the path rules in effect when they were made.
    if re.search(r'[<>"|?*\x00-\x1f]', output_folder):
        raise PlanError("결과 폴더명에 사용할 수 없는 문자가 있습니다.")
    output = checked_directory(root, output_folder)
    sources = list(iter_candidate_files(root))
    existing = _existing_hashes(output, {p.stat().st_size for p in sources})
    first_seen: dict[str, int] = {}
    reserved: set[str] = set()
    plans: list[MovePlan] = []
    for index, source in enumerate(sources, start=1):
        stamp = fingerprint(source)
        category, reason = _category(unicodedata.normalize("NFC", source.name))
        date_token = extract_date_token(source.name)
        target = checked_directory(root, output_folder, category, date_token)
        destination = make_unique_destination(target / source.name, reserved)
        duplicate = ""
        if stamp.sha256 in existing:
            duplicate = "기존 정리 파일과 중복"
        elif stamp.sha256 in first_seen:
            duplicate = f"{first_seen[stamp.sha256]}번과 중복"
        else:
            first_seen[stamp.sha256] = index
            reserved.add(_name_key(destination))
        plans.append(
            MovePlan(
                source,
                destination,
                category,
                date_token,
                reason,
                output_folder,
                duplicate,
                stamp,
            )
        )
    return plans


def validate_move_plans(plans: Iterable[MovePlan]) -> list[MovePlan]:
    """Rebuild the entire snapshot before the first write, including skipped rows."""
    batch = list(plans)
    if not batch:
        return []
    current = build_move_plans(batch[0].source.parent, batch[0].output_folder)
    if current != batch or any(a.stamp != b.stamp for a, b in zip(current, batch)):
        raise PlanError(
            "파일이나 이동 경로가 변경되었습니다. 다시 스캔하고 확인하세요."
        )
    return [plan for plan in current if not plan.duplicate]


def plans_to_rows(plans: Iterable[MovePlan]) -> list[dict[str, str]]:
    """Only controlled labels and sequence numbers go to downloadable reports."""
    rows = []
    for index, plan in enumerate(plans, start=1):
        decision = recognize_date(plan.source.name)
        rows.append(
            {
                "번호": str(index),
                "분류": plan.category,
                "날짜": plan.date_token,
                "날짜 확신도": decision.confidence,
                "날짜 근거": decision.evidence,
                "처리": "유지" if plan.duplicate else "이동",
                "확인 사항": plan.duplicate
                or ("동명 파일 · 이름 변경" if plan.renamed else ""),
                "근거": plan.reason,
            }
        )
    return rows


# A private run directory contains an immutable manifest and one pending marker
# per attempted file. Markers survive interruption between link and unlink.
_RUN = re.compile(r"\.butler-\d{8}-\d{6}-[0-9a-f]{12}")
_LEGACY_FIELDS = (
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
)
_FIELDS = (*_LEGACY_FIELDS, "rules_version")


class MoveInterrupted(PlanError):
    def __init__(self, completed: int, log_path: Path):
        self.completed = completed
        self.log_path = log_path
        super().__init__(
            f"{completed}건 이동 후 중단했습니다. 복구 기록을 확인하세요. "
            "파일 변경, 쓰기 권한 및 하드 링크 지원 여부를 확인하세요."
        )


def _exclusive_file(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def write_undo_log(plans: Iterable[MovePlan], log_path: Path) -> Path:
    """Private, relative CSV. Prefix both paths with ./ even for spreadsheet formulas."""
    log_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(
        log_path, "x", encoding="utf-8-sig", newline="", opener=_exclusive_file
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(_FIELDS)
        for plan in plans:
            stamp = plan.stamp
            if stamp is None:
                raise PlanError("검증되지 않은 이동 계획입니다.")
            relative = plan.destination.relative_to(plan.source.parent).as_posix()
            writer.writerow(
                (
                    f"./{plan.source.name}",
                    f"./{relative}",
                    plan.category,
                    plan.date_token,
                    plan.reason,
                    stamp.device,
                    stamp.inode,
                    stamp.size,
                    stamp.mtime_ns,
                    stamp.sha256,
                    "2",
                )
            )
        stream.flush()
        os.fsync(stream.fileno())
    return log_path


def _move(source: Path, destination: Path, stamp: FileStamp) -> None:
    """Never replace a late arrival or fall back to a cross-device copy."""
    if fingerprint(source) != stamp:
        raise PlanError("파일이 변경되었습니다.")
    os.link(source, destination, follow_symlinks=False)
    if fingerprint(destination) != stamp or not os.path.samestat(
        source.lstat(), destination.lstat()
    ):
        raise PlanError("이동 도중 파일이 변경되었습니다.")
    source.unlink()


@contextmanager
def _exclusive_run(log_path: Path) -> Iterator[None]:
    """Serialize changes across Streamlit tabs/processes. Closing releases the lock."""
    info = log_path.lstat()
    if _is_link(info) or not stat.S_ISREG(info.st_mode):
        raise PlanError("복구 기록이 일반 파일이 아닙니다.")
    with log_path.open("r+b") as stream:
        try:
            if sys.platform == "win32":
                import msvcrt

                # Lock a byte beyond the manifest so it remains readable.
                stream.seek(0, os.SEEK_END)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise PlanError(
                "다른 작업이 진행 중이거나 복구 기록을 잠글 수 없습니다."
            ) from exc
        yield


def apply_move_plans(
    plans: Iterable[MovePlan], dry_run: bool = False
) -> list[MovePlan]:
    moves = validate_move_plans(plans)
    if dry_run or not moves:
        return moves

    root = moves[0].source.parent
    output = checked_directory(root, moves[0].output_folder, create=True)
    run = output / f".butler-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:12]}"
    run.mkdir(mode=0o700)
    log_path = write_undo_log(moves, run / "undo.csv")
    with _exclusive_run(log_path):
        _execute_moves(root, log_path, moves)
    return moves


def _execute_moves(root: Path, log_path: Path, moves: list[MovePlan]) -> None:
    run = log_path.parent
    checksum = fingerprint(log_path).sha256
    with open(
        run / "checksum", "x", encoding="ascii", opener=_exclusive_file
    ) as stream:
        stream.write(checksum)
        stream.flush()
        os.fsync(stream.fileno())
    for index, plan in enumerate(moves):
        try:
            checked_directory(
                root, plan.output_folder, plan.category, plan.date_token, create=True
            )
            checked_directory(root, plan.output_folder, run.name)
            with open(
                run / f"pending-{index}", "x", encoding="ascii", opener=_exclusive_file
            ) as marker:
                # Empty markers cannot be torn halfway through a write.
                os.fsync(marker.fileno())
            assert plan.stamp is not None
            _move(plan.source, plan.destination, plan.stamp)
        except (OSError, PlanError, NotImplementedError) as exc:
            raise MoveInterrupted(index, log_path) from exc


def list_recoveries(
    folder: Path, output_folder: str = DEFAULT_OUTPUT_FOLDER
) -> list[str]:
    output = checked_directory(checked_folder(folder), output_folder)
    if not output.exists():
        return []
    runs = []
    for path in output.iterdir():
        if _RUN.fullmatch(path.name):
            checked_directory(output, path.name)
            if any(path.glob("pending-*")):
                runs.append(path.name)
    return sorted(runs, reverse=True)


def _parse_row(root: Path, output: str, row: list[str], *, legacy: bool) -> MovePlan:
    if not legacy:
        if len(row) != len(_FIELDS) or row[-1] != "2":
            raise ValueError
        row = row[:-1]
    src, dest, category, date, reason, device, inode, size, mtime, digest = row
    name = src.removeprefix("./")
    target_name = dest.rsplit("/", 1)[-1]
    check_component(name)
    check_component(target_name)
    source = root / name
    expected_category, expected_reason = _category(
        name if legacy else unicodedata.normalize("NFC", name)
    )
    expected_date = _legacy_date_token(name) if legacy else extract_date_token(name)
    # Reconstruct the exact managed path, never act on a path supplied by CSV.
    expected = f"./{output}/{category}/{date}/{target_name}"
    suffix = re.escape(source.suffix)
    renamed = re.fullmatch(
        re.escape(source.stem) + r" \([1-9][0-9]*\)" + suffix, target_name
    )
    if (
        name.startswith(".")
        or name in IGNORED_NAMES
        or src != f"./{name}"
        or dest != expected
        or category != expected_category
        or date != expected_date
        or reason != expected_reason
        or (name != target_name and not renamed)
        or not re.fullmatch("[0-9a-f]{64}", digest)
    ):
        raise PlanError("복구 기록의 경로나 형식이 잘못되었습니다.")
    stamp = FileStamp(int(device), int(inode), int(size), int(mtime), digest)
    destination = root / output / category / date / target_name
    return MovePlan(source, destination, category, date, reason, output, stamp=stamp)


@dataclass(frozen=True)
class RecoveryItem:
    index: int
    plan: MovePlan
    status: str


def _recovery_status(plan: MovePlan) -> str:
    try:
        checked_directory(
            plan.source.parent, plan.output_folder, plan.category, plan.date_token
        )
        if os.path.lexists(plan.source):
            if fingerprint(plan.source) != plan.stamp:
                return "원래 위치에 다른 파일이 있음"
            if (
                os.path.lexists(plan.destination)
                and fingerprint(plan.destination) == plan.stamp
            ):
                return "중단된 연결 정리"
            return "이미 원래 위치에 있음"
        if not os.path.lexists(plan.destination):
            return "이동 파일 없음"
        if fingerprint(plan.destination) != plan.stamp:
            return "이동 파일 변경됨"
        return "복구 가능"
    except (OSError, PlanError):
        return "경로 또는 파일 확인 필요"


def _run_directory(folder: Path, output_folder: str, run_name: str) -> Path:
    if not _RUN.fullmatch(run_name):
        raise PlanError("복구 기록 이름이 잘못되었습니다.")
    return checked_directory(checked_folder(folder), output_folder, run_name)


def preview_recovery(
    folder: Path, output_folder: str, run_name: str
) -> list[RecoveryItem]:
    run = _run_directory(folder, output_folder, run_name)
    root = run.parent.parent
    log = run / "undo.csv"
    checksum = run / "checksum"
    try:
        if (
            fingerprint(checksum).size != 64
            or checksum.read_text(encoding="ascii") != fingerprint(log).sha256
        ):
            raise ValueError
        with log.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            fields = tuple(next(reader, []))
            if fields not in (_LEGACY_FIELDS, _FIELDS):
                raise ValueError
            moves = [
                _parse_row(root, output_folder, row, legacy=fields == _LEGACY_FIELDS)
                for row in reader
            ]
        if (
            not moves
            or len({p.source for p in moves}) != len(moves)
            or len({p.destination for p in moves}) != len(moves)
        ):
            raise ValueError
        items = []
        for marker in sorted(run.glob("pending-*")):
            index = int(marker.name.removeprefix("pending-"))
            if (
                marker.name != f"pending-{index}"
                or not 0 <= index < len(moves)
                or fingerprint(marker).size != 0
            ):
                raise ValueError
            plan = moves[index]
            items.append(RecoveryItem(index, plan, _recovery_status(plan)))
        return sorted(items, key=lambda item: item.index, reverse=True)
    except (ValueError, csv.Error) as exc:
        raise PlanError(
            "복구 기록이 손상되었거나 변경되었습니다. 파일은 그대로 두었습니다."
        ) from exc


def undo_moves(
    folder: Path,
    output_folder: str,
    run_name: str,
    *,
    reviewed: list[RecoveryItem] | None = None,
) -> list[RecoveryItem]:
    """Restore independently, retaining unresolved markers for a safe retry."""
    run = _run_directory(folder, output_folder, run_name)
    with _exclusive_run(run / "undo.csv"):
        items = preview_recovery(folder, output_folder, run_name)
        if reviewed is not None and (
            items != reviewed
            or any(a.plan.stamp != b.plan.stamp for a, b in zip(items, reviewed))
        ):
            raise PlanError(
                "복구 대상이 바뀌었습니다. 복구 미리보기를 다시 확인하세요."
            )
        return _restore_items(items, output_folder, run_name)


def _restore_items(
    items: list[RecoveryItem], output_folder: str, run_name: str
) -> list[RecoveryItem]:
    results = []
    for item in items:
        plan = item.plan
        status = _recovery_status(plan)
        try:
            if status == "복구 가능":
                assert plan.stamp is not None
                _move(plan.destination, plan.source, plan.stamp)
            elif status == "중단된 연결 정리":
                # A crash between link and unlink left both names for one inode.
                if not os.path.samestat(plan.source.lstat(), plan.destination.lstat()):
                    raise PlanError("연결이 변경되었습니다.")
                plan.destination.unlink()
            elif status != "이미 원래 위치에 있음":
                results.append(RecoveryItem(item.index, plan, status))
                continue
            run = checked_directory(plan.source.parent, output_folder, run_name)
            (run / f"pending-{item.index}").unlink()
            status = "복구 완료" if status != "이미 원래 위치에 있음" else status
        except (OSError, PlanError, NotImplementedError):
            status = "복구 중단 · 다시 확인 필요"
        results.append(RecoveryItem(item.index, plan, status))
    return results
