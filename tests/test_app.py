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
