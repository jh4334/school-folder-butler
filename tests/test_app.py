"""Streamlit에서 교사가 사용하는 버튼 순서를 임시 폴더로 직접 확인합니다."""

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from organizer import list_recoveries

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def open_folder(folder: Path) -> AppTest:
    app = AppTest.from_file(APP, default_timeout=10).run()
    assert not app.exception
    assert app.button[0].disabled
    return app.text_input[0].input(str(folder)).run()


def test_preview_confirm_move_and_restore_in_new_session(tmp_path: Path) -> None:
    source = tmp_path / "가상문서_공문.txt"
    source.write_bytes(b"sample")
    app = open_folder(tmp_path)
    app.button[0].click().run()
    assert app.button[2].disabled
    assert not app.text
    assert source.name not in app.dataframe[0].value.to_csv()
    assert str(tmp_path) not in app.dataframe[0].value.to_csv()
    app.checkbox[0].check().run()
    assert source.name in app.text[0].value
    assert str(tmp_path) not in app.text[0].value
    assert "가상문서" not in app.dataframe[0].value.to_csv()
    app.checkbox[1].check().run()
    assert list(tmp_path.iterdir()) == [source]
    assert not app.button[2].disabled
    app.button[2].click().run()
    assert not app.exception and "1건 이동 완료" in app.success[0].value
    assert not source.exists()

    app = open_folder(tmp_path)
    app.button[1].click().run()
    app.button[2].click().run()
    assert app.button[3].disabled
    assert not app.text
    assert not source.exists()
    app.checkbox[1].check().run()
    app.button[3].click().run()
    assert not app.exception and "1건 복구 완료" in app.success[0].value
    assert source.read_bytes() == b"sample"
    assert list_recoveries(tmp_path) == []


def test_settings_and_rescan_reset_approval_and_private_view(tmp_path: Path) -> None:
    source = tmp_path / "연습.txt"
    source.write_bytes(b"sample")
    app = open_folder(tmp_path)
    app.button[0].click().run()
    app.checkbox[0].check().run()
    app.checkbox[1].check().run()
    app.button[0].click().run()
    assert app.button[2].disabled and not app.checkbox[0].value
    app.checkbox[1].check().run()
    app.text_input[1].input("새결과").run()
    assert not app.checkbox and not app.dataframe
    app.button[0].click().run()
    assert app.button[2].disabled
    app.checkbox[1].check().run()
    source.write_bytes(b"changed")
    app.button[2].click().run()
    assert "다시 스캔" in app.error[0].value
    assert list(tmp_path.iterdir()) == [source]


def test_duplicate_only_and_errors_are_safe(tmp_path: Path) -> None:
    source = tmp_path / "연습.txt"
    source.write_bytes(b"example")
    target = tmp_path / "정리완료" / "99_기타" / "날짜없음"
    target.mkdir(parents=True)
    (target / "다른이름.txt").write_bytes(b"example")
    app = open_folder(tmp_path)
    app.button[0].click().run()
    assert all("실제 정리 실행" not in b.label for b in app.button)
    assert "모든 파일이 중복" in app.info[0].value
    app.text_input[0].input(str(tmp_path / "없음")).run()
    app.button[0].click().run()
    assert app.error and not app.exception
    assert str(tmp_path) not in app.error[0].value
    assert not app.dataframe
    assert source.exists()


def test_interrupted_move_has_private_actionable_error(tmp_path: Path) -> None:
    source = tmp_path / "연습.txt"
    source.write_bytes(b"example")
    app = open_folder(tmp_path)
    app.button[0].click().run()
    app.checkbox[1].check().run()
    with patch("organizer.os.link", side_effect=PermissionError(str(source))):
        app.button[2].click().run()
    assert not app.exception
    assert "복구 기록" in app.error[0].value
    assert str(source) not in app.error[0].value
    assert source.read_bytes() == b"example"


def test_preview_explains_missing_dates_without_exposing_filenames(
    tmp_path: Path,
) -> None:
    for name in ("2026년3월2일", "20260229", "2026-03-02_2026-04-01", "자료"):
        (tmp_path / f"비공개_{name}.txt").write_bytes(name.encode())
    (tmp_path / "중복.txt").write_bytes("자료".encode())
    app = open_folder(tmp_path)
    app.button[0].click().run()
    assert not app.exception and app.button[2].disabled
    assert "이동 예정 중 3건" in app.warning[0].value
    report = app.dataframe[0].value
    assert set(report["날짜 확신도"]) == {"높음", "낮음", "판단 불가"}
    assert "2026-03-02" in set(report["날짜"])
    readable = "\n".join(block.value for block in app.markdown)
    for label in (
        "달력에 없는 날짜",
        "한글 연월일",
        "서로 다른 날짜가 여러 개",
        "날짜 표기 없음",
    ):
        assert label in readable
    assert "비공개" not in readable and "비공개" not in report.to_csv()
    assert len(list(tmp_path.iterdir())) == 5


def test_readable_preview_is_paged_and_resets_on_scan(tmp_path: Path) -> None:
    for index in range(21):
        (tmp_path / f"가상_{index:02d}.txt").write_bytes(str(index).encode())
    app = open_folder(tmp_path)
    app.button[0].click().run()
    assert app.number_input[0].value == 1
    app.number_input[0].set_value(2).run()
    assert any("번호 21 ·" in b.value for b in app.markdown)
    assert not any("번호 1 ·" in b.value for b in app.markdown)
    app.button[0].click().run()
    assert app.number_input[0].value == 1 and app.button[2].disabled
