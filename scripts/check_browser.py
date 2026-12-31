"""Smoke run against a dedicated loopback-only Streamlit instance."""

import argparse
import csv
import io
import tempfile
from pathlib import Path

from playwright.sync_api import Browser, Locator, expect, sync_playwright

URL = "http://127.0.0.1:8517"


def run(browser: Browser, width: int, height: int, axe: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="butler-ui-") as temp:
        root = Path(temp)
        mobile = width < 600
        page = browser.new_page(
            viewport={"width": width, "height": height},
            is_mobile=mobile,
            has_touch=mobile,
            locale="ko-KR",
        )
        page.set_default_timeout(9000)
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(URL)

        def btn(name: str) -> Locator:
            return page.get_by_role("button", name=name)

        def check(stage: str) -> None:
            page.evaluate("async () => { await document.fonts.ready; }")
            expect(page.locator('[data-testid="stException"]')).to_have_count(0)
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            if not page.evaluate('typeof axe !== "undefined"'):
                page.add_script_tag(path=axe)
            violations = page.evaluate(
                """async () => {
                  const result = await axe.run(document, {
                    runOnly: {
                      type: 'tag',
                      values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']
                    }
                  })
                  return result.violations.map(issue => [
                    issue.id,
                    issue.nodes.slice(0, 2).map(n => [n.target, n.failureSummary])
                  ])
                }"""
            )
            print(width, stage, "violations", violations, flush=True)
            assert not violations

        def set_path(path: Path) -> None:
            if mobile:
                btn("Expand sidebar").tap()
            field = page.get_by_label("정리할 폴더 경로", exact=True)
            field.fill(str(path))
            field.press("Enter")
            if mobile:
                btn("Collapse sidebar").tap()
            expect(btn("폴더 스캔")).to_be_enabled()

        def consent_and_apply(check_label: str, button_name: str) -> None:
            action = btn(button_name)
            expect(action).to_be_disabled()
            checkbox = page.get_by_role("checkbox", name=check_label)
            checkbox.focus()
            page.keyboard.press("Space")
            expect(action).to_be_enabled()
            action.focus()
            page.keyboard.press("Enter")

        def read_table(message: str) -> None:
            summary = page.locator("summary").filter(has_text="표 내용을 글로 읽기")
            if mobile:
                summary.tap()
            else:
                summary.focus()
                page.keyboard.press("Enter")
            expect(page.get_by_text(message).first).to_be_visible()

        expect(btn("폴더 스캔")).to_be_disabled()
        set_path(root / "없는폴더")
        btn("폴더 스캔").click()
        expect(
            page.get_by_text("폴더나 파일을 찾을 수 없습니다", exact=False)
        ).to_be_visible()
        assert str(root) not in page.locator("main").inner_text()
        check("missing")
        set_path(root)
        btn("폴더 스캔").click()
        expect(
            page.get_by_text("정리할 일반 파일이 없습니다", exact=False)
        ).to_be_visible()
        docs = {
            "비공개_2024년 2월 29일_회의록.txt": b"one",
            "비공개_20250229_공문.txt": b"two",
            "비공개_20260302_20260303_평가.txt": b"three",
            "중복.txt": b"three",
        }
        for name, content in docs.items():
            (root / name).write_bytes(content)
        originals = {p.name: p.read_bytes() for p in root.iterdir()}
        btn("폴더 스캔").click()
        expect(page.get_by_text("이동 예정 중 2건", exact=False)).to_be_visible()
        assert sorted(originals) == sorted(p.name for p in root.iterdir())
        read_table("날짜 근거 한글 연월일")
        assert "비공개" not in page.locator("main").inner_text()
        with page.expect_download() as direct:
            btn("파일명·경로 없는 정리안 CSV").click()
        data = direct.value.path().read_text(encoding="utf-8-sig")
        assert "비공개" not in data and str(root) not in data
        rows = list(csv.DictReader(io.StringIO(data)))
        assert len(rows) == 4 and sum(r["처리"] == "유지" for r in rows) == 1
        assert {r["날짜"] for r in rows} == {"2024-02-29", "날짜없음"}
        assert "달력에 없는 날짜" in data and "서로 다른 날짜가 여러 개" in data
        check("preview")
        consent_and_apply("정리안을 확인했습니다", "실제 정리 실행")
        expect(page.get_by_text("3건 이동 완료", exact=False)).to_be_visible()
        assert (root / "중복.txt").read_bytes() == b"three"
        assert len([p for p in root.iterdir() if p.is_file()]) == 1
        assert (
            root / "정리완료" / "04_회의록" / "2024-02-29" / next(iter(docs))
        ).read_bytes() == b"one"
        page.reload()
        set_path(root)
        btn("이전 정리").click()
        btn("복구 미리보기").click()
        read_table("상태 복구 가능")
        check("recovery")
        consent_and_apply("확인했습니다. 가능한 항목", "되돌리기 실행")
        expect(page.get_by_text("3건 복구 완료", exact=False)).to_be_visible()
        assert {
            p.name: p.read_bytes() for p in root.iterdir() if p.is_file()
        } == originals
        assert not list(root.rglob("pending-*"))
        assert not errors, errors
        print(width, "flow ok", flush=True)
        page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--axe", required=True, type=Path, help="Local axe-core/axe.min.js"
    )
    parser.add_argument("--chromium", type=Path, help="Optional Chromium executable")
    args = parser.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium, headless=True)
        print("Chromium", browser.version, flush=True)
        for width, height in [(1366, 850), (375, 812), (320, 640)]:
            run(browser, width, height, args.axe)
        browser.close()
