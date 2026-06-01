from __future__ import annotations

import csv
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class CategoryRule:
    folder: str
    keywords: tuple[str, ...]


@dataclass(frozen=True)
class MovePlan:
    source: Path
    destination: Path
    category: str
    date_token: str
    reason: str


CATEGORY_RULES: tuple[CategoryRule, ...] = (
    CategoryRule("01_가정통신문", ("가정통신문", "안내장", "통신문", "학부모")),
    CategoryRule("02_공문", ("공문", "교육청", "시행", "접수", "발송")),
    CategoryRule("03_예산_지출", ("예산", "지출", "품의", "정산", "영수증", "구매")),
    CategoryRule("04_회의록", ("회의록", "협의회", "회의", "협의", "위원회")),
    CategoryRule("05_평가", ("평가", "고사", "성적", "채점", "수행평가", "시험")),
    CategoryRule("06_학생_생활", ("학생", "상담", "생활", "출결", "학적", "보건")),
)

DATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?P<y>20\d{2})[-_. ]?(?P<m>0?[1-9]|1[0-2])[-_. ]?(?P<d>0?[1-9]|[12]\d|3[01])"),
)

IGNORED_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
DEFAULT_OUTPUT_FOLDER = "정리완료"


def categorize_file(filename: str) -> str:
    lowered = filename.lower()
    for rule in CATEGORY_RULES:
        for keyword in rule.keywords:
            if keyword.lower() in lowered:
                return rule.folder
    return "99_기타"


def category_reason(filename: str) -> str:
    lowered = filename.lower()
    for rule in CATEGORY_RULES:
        for keyword in rule.keywords:
            if keyword.lower() in lowered:
                return f"키워드: {keyword}"
    return "일치 키워드 없음"


def extract_date_token(filename: str) -> str:
    for pattern in DATE_PATTERNS:
        match = pattern.search(filename)
        if not match:
            continue
        year = int(match.group("y"))
        month = int(match.group("m"))
        day = int(match.group("d"))
        return f"{year:04d}-{month:02d}-{day:02d}"
    return "날짜없음"


def make_unique_destination(destination: Path) -> Path:
    if not destination.exists():
        return destination
    stem = destination.stem
    suffix = destination.suffix
    parent = destination.parent
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def iter_candidate_files(folder: Path) -> Iterable[Path]:
    for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if path.is_dir():
            continue
        if path.name in IGNORED_NAMES or path.name.startswith("."):
            continue
        yield path


def build_move_plans(folder: Path, output_folder: str = DEFAULT_OUTPUT_FOLDER) -> list[MovePlan]:
    folder = Path(folder).expanduser().resolve()
    if not folder.exists():
        raise FileNotFoundError(f"폴더가 없습니다: {folder}")
    if not folder.is_dir():
        raise NotADirectoryError(f"폴더가 아닙니다: {folder}")

    plans: list[MovePlan] = []
    for source in iter_candidate_files(folder):
        category = categorize_file(source.name)
        date_token = extract_date_token(source.name)
        destination = folder / output_folder / category / date_token / source.name
        destination = make_unique_destination(destination)
        plans.append(
            MovePlan(
                source=source,
                destination=destination,
                category=category,
                date_token=date_token,
                reason=category_reason(source.name),
            )
        )
    return plans


def apply_move_plans(plans: Iterable[MovePlan], dry_run: bool = False) -> list[MovePlan]:
    applied: list[MovePlan] = []
    for plan in plans:
        destination = make_unique_destination(plan.destination)
        final_plan = MovePlan(plan.source, destination, plan.category, plan.date_token, plan.reason)
        if not dry_run:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(plan.source), str(destination))
        applied.append(final_plan)
    return applied


def write_undo_log(plans: Iterable[MovePlan], log_path: Path) -> Path:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["source", "destination", "category", "date_token", "reason"])
        writer.writeheader()
        for plan in plans:
            writer.writerow(
                {
                    "source": str(plan.source),
                    "destination": str(plan.destination),
                    "category": plan.category,
                    "date_token": plan.date_token,
                    "reason": plan.reason,
                }
            )
    return log_path


def plans_to_rows(plans: Iterable[MovePlan]) -> list[dict[str, str]]:
    return [
        {
            "파일명": plan.source.name,
            "분류": plan.category,
            "날짜": plan.date_token,
            "이동 전": str(plan.source),
            "이동 후": str(plan.destination),
            "근거": plan.reason,
        }
        for plan in plans
    ]
