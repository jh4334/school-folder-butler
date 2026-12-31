"""Filename dates only. Never include matching source text in report labels."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

NO_DATE = "날짜없음"


@dataclass(frozen=True)
class DateResult:
    token: str
    confidence: str
    evidence: str


# Month/day ranges are deliberately not enforced here. Reject the whole
# candidate with date(), never backtrack into a shorter, valid-looking prefix.
_CANDIDATE = re.compile(
    r"(?<!\d)(?P<year>[0-9]{4})(?:"
    r"(?P<compact>[0-9]{4})"
    r"|\s*년\s*(?P<km>[0-9]{1,2})\s*월\s*(?P<kd>[0-9]{1,2})\s*일"
    r"|\s*(?P<sep>[-._ ])\s*(?P<m>[0-9]{1,2})\s*(?P=sep)\s*(?P<d>[0-9]{1,2})"
    r")(?!\d)"
)
_IDENTIFIER = re.compile(
    r"(?:번호|학번|사번|코드|버전|(?<![a-z])(?:id|no|v|ver|rev|version))[\s.:_#=-]*$",
    re.IGNORECASE,
)
_INCOMPLETE = re.compile(r"\d{4,}|\d{2}\s*[-._년 ]\s*\d{1,2}|\d{1,2}\s*월")


def recognize_date(filename: str) -> DateResult:
    """Resolve one distinct calendar day. Do not infer centuries or range ends."""
    name = unicodedata.normalize("NFC", filename)
    found: list[DateResult] = []
    rejected = ""
    for match in _CANDIDATE.finditer(name):
        before, after = name[: match.start()], name[match.end() :]
        if re.match(r"\.?\s*[-~～–—]\s*\d", after) or re.search(
            r"\d(?:일)?\s*[~～–—]\s*$", before
        ):
            return DateResult(NO_DATE, "낮음", "날짜 범위 표기")
        compact = match["compact"]
        if (
            _IDENTIFIER.search(before)
            or after.startswith(("학년", "반", "차", "번", "호"))
            or (compact and re.search("[a-zA-Z]", before[-1:] + after[:1]))
        ):
            rejected = "번호 또는 버전으로 보이는 표기"
            continue

        year = int(match["year"])
        if not 1900 <= year <= 2099:
            rejected = "지원 연도 범위 밖"
            continue
        if compact:
            month, day = compact[:2], compact[2:]
            evidence = "8자리 숫자"
        elif match["km"]:
            month, day = match["km"], match["kd"]
            evidence = "한글 연월일"
        else:
            month, day = match["m"], match["d"]
            evidence = "구분자로 나눈 연월일"
        try:
            token = date(year, int(month), int(day)).isoformat()
        except ValueError:
            rejected = "달력에 없는 날짜"
            continue
        found.append(DateResult(token, "보통" if compact else "높음", evidence))

    if len({item.token for item in found}) > 1:
        return DateResult(NO_DATE, "낮음", "서로 다른 날짜가 여러 개")
    if found and rejected:
        return DateResult(NO_DATE, "낮음", "날짜와 불확실한 표기가 함께 있음")
    if rejected:
        return DateResult(NO_DATE, "낮음", rejected)
    if len(found) > 1:
        return DateResult(found[0].token, "높음", "같은 날짜가 반복됨")
    if found:
        return found[0]
    if _INCOMPLETE.search(name):
        return DateResult(NO_DATE, "낮음", "불완전하거나 지원하지 않는 형식")
    return DateResult(NO_DATE, "판단 불가", "날짜 표기 없음")
