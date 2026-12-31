# 날짜 분류와 되돌리기 검증

기준은 `main`의 `6b96a32`와 1차 복구 브랜치의 `91529ff`입니다. 이전 실험의 파일명 원본은 저장소에 없어서 2026년의 365일을 세 형식으로 재구성했습니다. 가상 이름과 임시 폴더만 사용했습니다.

## 파일명 2,203건

[비교 코드](../tests/test_date_matrix.py)는 달력에서 기대값을 만들고, 각 버전의 `extract_date_token`을 호출합니다. 표의 수치는 기대했던 날짜 또는 `날짜없음`과 일치한 건수입니다.

| 가상 파일명 | 건수 | main | 1차 | 이번 변경 |
|---|---:|---:|---:|---:|
| 2026년 매일, 하이픈·8자리·점 구분 각 365건 | 1,095 | 270 | 1,095 | 1,095 |
| 2024년 매일, 한글 연월일 | 366 | 0 | 0 | 366 |
| 긴 접수번호 속 날짜처럼 보이는 숫자 | 365 | 0 | 0 | 365 |
| 시작일과 다음 날을 물결표로 연결한 범위 | 365 | 0 | 0 | 365 |
| 매월 마지막 날에서 일 숫자를 1 늘린 잘못된 표기 | 12 | 0 | 0 | 12 |
| **합계** | **2,203** | **270** | **1,095** | **2,203** |

기본 세 형식의 잘못된 날짜 825건은 1차에서 해결됐습니다. 이번에 해결한 항목은 한글 날짜 누락 366건과 단일 날짜로 처리하면 안 되는 742건입니다. 범위는 날짜 하나를 임의로 고르지 않는다는 정책으로 평가했습니다. 이 자료만으로 실제 학교 파일의 정확도를 추정할 수 없습니다.

별도 [규칙 테스트](../tests/test_date_rules.py)에서는 1900년과 2000년의 윤년 차이, 두 자리 연도, 번호·버전 단서, 다른 표기의 같은 날, 서로 다른 날, 잘못된 날짜의 일부만 인식하는 오류 등을 확인합니다. 문서 번호가 독립된 여덟 자리 날짜와 똑같으면 구분할 수 없습니다. 미리보기에서 ‘보통’으로 표시합니다.

## 실행과 복구

- Linux, Python 3.12.14, Streamlit 1.69.0에서 pytest 130개가 통과했습니다. 원래 테스트 40개도 포함됩니다. 엄격한 mypy 검사, Ruff 검사, Python 바이트코드 컴파일을 수행했습니다. 별도 패키지 빌드 설정과 GitHub Actions 워크플로는 없습니다.
- [대량 복구 테스트](../tests/test_date_matrix.py)는 서로 다른 내용의 임시 파일 1,095개를 만들고 미리보기, 실제 하드 링크 이동, 복구 미리보기, 역순 복구를 실행합니다. 이동 경로, 원래 파일명과 내용, 미복구 표시가 남지 않은 것을 확인했습니다.
- 1차 커밋의 코드로 잘못된 날짜, 한글, 1999년, 복수 날짜, 분해형 한글 등을 포함한 임시 파일 6개를 정리했습니다. 새 코드로 6개 모두 복구했습니다. [호환성 테스트](../tests/test_compatibility.py)도 이전 형식과 잘못된 새 기록을 독립 검증합니다.
- Windows는 예약 이름, 드라이브·공유 경로, 금지 문자, 정션 속성, 다른 장치를 모델링했습니다. macOS는 분해형 한글과 대소문자·유니코드 정규화 충돌을 모델링했습니다. 하드 링크 미지원, 다른 볼륨, 권한 오류, 복구 재시도를 모의했습니다. Windows·macOS 실기기, NTFS·APFS, 파일 잠금 및 네트워크 드라이브의 실제 동작은 미확인입니다.

## 재현

저장소 루트에서 README의 의존성을 설치한 뒤 실행합니다. 아래 비교 명령은 POSIX 셸용입니다.

```bash
python -m pytest -q
python -m py_compile app.py organizer.py date_rules.py
python -m pip install mypy pandas-stubs ruff playwright
python -m mypy --strict app.py organizer.py date_rules.py tests scripts
ruff check app.py organizer.py date_rules.py tests scripts
for rev in 6b96a32 91529ff; do
  folder=$(mktemp -d)
  git show "$rev:organizer.py" > "$folder/organizer.py"
  PYTHONPATH="$folder" python tests/test_date_matrix.py
done
PYTHONPATH=. python tests/test_date_matrix.py
```

## 브라우저와 접근성

[Playwright 검사](../scripts/check_browser.py)에서 Chromium 156의 1366×850, 375×812, 320×640 화면을 사용했습니다. 없는 폴더, 빈 폴더, 날짜 없는 파일 수, 중복 유지, CSV의 파일명·경로 제외, 동의 전 실행 차단, 이동, 새 세션 복구와 원본 대조를 확인했습니다. 작은 화면의 사이드바와 글로 읽기는 터치로, 동의와 실행은 Space와 Enter로 조작했습니다.

세 화면의 경로 오류·정리안·복구 미리보기 9개 상태에서 페이지 가로 넘침과 axe-core 4.14.1의 WCAG 2.0·2.1 A/AA 자동 검사 위반은 검출되지 않았습니다. 실제 모바일 기기, 스크린 리더와 모든 WCAG 기준에 대한 수동 검증은 수행하지 않았습니다.

첫 번째 터미널에서 전용 로컬 서버를 시작합니다.

```bash
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8517 --server.headless true --browser.gatherUsageStats false
```

두 번째 터미널에서 Playwright와 로컬 axe-core를 사용합니다. 기존 Chromium을 쓰려면 설치 명령을 생략하고 검사 명령에 `--chromium /경로/실행파일`을 추가합니다. 이 도구들은 개발 검증에만 필요합니다.

```bash
python -m playwright install chromium
tools_dir=$(mktemp -d)
npm install --prefix "$tools_dir" --ignore-scripts --no-audit --no-fund axe-core@4.14.1
python scripts/check_browser.py --axe "$tools_dir/node_modules/axe-core/axe.min.js"
```
