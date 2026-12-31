from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pandas as pd
import streamlit as st

from date_rules import NO_DATE
from organizer import (
    DEFAULT_OUTPUT_FOLDER,
    MovePlan,
    PlanError,
    RecoveryItem,
    apply_move_plans,
    build_move_plans,
    list_recoveries,
    plans_to_rows,
    preview_recovery,
    undo_moves,
)

st.set_page_config(
    page_title="School Folder Butler",
    page_icon="🗂️",
    layout="wide",
)

st.markdown(
    """
    <style>
    .stApp { background: #f7f9fc; color: #111827; }
    [data-testid="stSidebar"] { background: #ffffff; border-right: 1px solid #e5e7eb; }
    .hero {
        background: linear-gradient(135deg, #164482, #00645e);
        padding: 28px 32px;
        border-radius: 24px;
        color: white;
        box-shadow: 0 18px 40px rgba(49,130,246,.20);
        margin-bottom: 18px;
    }
    .hero h1 { margin: 0; font-size: 2.25rem; color: white; }
    .hero p { margin: 10px 0 0 0; font-size: 1.05rem; opacity: .95; }
    @media (max-width: 640px) {
        .hero { padding: 18px; border-radius: 16px; }
        .hero h1 { font-size: 1.55rem; overflow-wrap: anywhere; }
    }
    .privacy {
        background: #ecfdf5;
        color: #065f46;
        border: 1px solid #a7f3d0;
        border-radius: 16px;
        padding: 14px 16px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="hero">
      <h1>🗂️ School Folder Butler</h1>
      <p>다운로드/업무 폴더에 쌓인 학교 문서를 날짜와 업무 유형별로 미리보기 후 정리하는 로컬 자동화 도우미</p>
    </div>
    """,
    unsafe_allow_html=True,
)


def clear_preview() -> None:
    for key in ("plans", "runs", "recovery", "selected_run"):
        st.session_state.pop(key, None)
    st.session_state["review_id"] = uuid4().hex


def show_error(exc: Exception) -> None:
    if isinstance(exc, PlanError):
        st.error(str(exc))
    elif isinstance(exc, FileNotFoundError):
        st.error("폴더나 파일을 찾을 수 없습니다. 경로를 확인하고 다시 스캔하세요.")
    else:
        st.error("폴더에 접근할 수 없습니다. 경로, 파일 사용 여부와 권한을 확인하세요.")


def show_readable_rows(rows: list[dict[str, str]], key: str) -> None:
    """A paged text alternative to the canvas grid, also for narrow screens."""
    with st.expander("표 내용을 글로 읽기"):
        pages = (len(rows) + 19) // 20
        start = 0
        if pages > 1:
            page = st.number_input(
                f"읽을 쪽 (총 {pages}쪽)", min_value=1, max_value=pages, key=key
            )
            start = (page - 1) * 20
        for row in rows[start : start + 20]:
            st.markdown(" · ".join(f"{k} {v}" for k, v in row.items() if v))


def show_details(plans: list[MovePlan], key: str, *, restoring: bool = False) -> None:
    if st.checkbox("이 화면에서만 파일명과 상대 경로 보기", key=key):
        st.caption(
            "파일명에 개인정보가 있을 수 있습니다. 화면 공유와 캡처에 주의하세요."
        )
        for index, plan in enumerate(plans, 1):
            target = plan.destination.relative_to(plan.source.parent)
            if restoring:
                st.text(f"{index}. {target} → {plan.source.name}")
            else:
                st.text(
                    f"{index}. {plan.source.name} → {'원래 위치 유지' if plan.duplicate else target}"
                )


with st.sidebar:
    st.header("실행 설정")
    folder_text = st.text_input(
        "정리할 폴더 경로",
        placeholder="예) ~/Downloads",
        help="앱을 실행한 컴퓨터의 폴더입니다. 처음에는 가상 파일만 있는 연습 폴더를 사용하세요.",
        type="password",
        on_change=clear_preview,
    )
    output_folder = st.text_input(
        "정리 결과 폴더명", value=DEFAULT_OUTPUT_FOLDER, on_change=clear_preview
    )
    st.caption("결과 폴더는 정리할 폴더 바로 아래에 만듭니다.")

folder = Path(folder_text)
ready = bool(folder_text.strip() and output_folder.strip())

st.markdown(
    "<div class='privacy'>🔒 내 PC에서만 실행하세요. 분류에는 파일명을 사용하고, 중복과 변경을 확인하기 위해 파일 내용을 로컬에서 읽습니다. 미리보기에서는 파일을 이동하거나 폴더를 만들지 않습니다.</div>",
    unsafe_allow_html=True,
)
col1, col2 = st.columns(2)
scan = col1.button(
    "🔎 폴더 스캔 / 정리안 미리보기",
    type="primary",
    disabled=not ready,
)
history = col2.button("↩️ 이전 정리 / 중단된 작업 찾기", disabled=not ready)
if ready and (scan or history):
    clear_preview()
    try:
        if scan:
            st.session_state["plans"] = build_move_plans(folder, output_folder)
        else:
            st.session_state["runs"] = list_recoveries(folder, output_folder)
    except (OSError, ValueError, RuntimeError) as exc:
        show_error(exc)

review_id = st.session_state.get("review_id", "")
plans: list[MovePlan] = st.session_state.get("plans", [])
if plans:
    st.subheader("정리안 미리보기")
    duplicates = sum(bool(plan.duplicate) for plan in plans)
    count = len(plans) - duplicates
    a, b, c = st.columns(3)
    a.metric("이동 예정", f"{count}건")
    b.metric("중복 · 원래 위치 유지", f"{duplicates}건")
    c.metric(
        "동명 · 이름 변경", f"{sum(p.renamed and not p.duplicate for p in plans)}건"
    )
    rows = plans_to_rows(plans)
    unresolved = sum(p.date_token == NO_DATE and not p.duplicate for p in plans)
    if unresolved:
        st.warning(
            f"이동 예정 중 {unresolved}건은 날짜를 정하지 못해 ‘날짜없음’ 폴더로 갑니다. "
            "날짜 근거를 확인하세요. 날짜를 고치려면 실행 전에 파일명을 바꾸고 다시 스캔하세요."
        )
    st.caption(
        "날짜 확신도는 표기 형식에 따른 판단입니다. 높음은 한글·구분자 표기나 같은 날짜의 반복, "
        "보통은 8자리 숫자입니다. 낮음과 판단 불가는 날짜를 정하지 않습니다."
    )
    df = pd.DataFrame(rows)
    st.dataframe(df, hide_index=True)
    show_readable_rows(rows, "preview-page-" + review_id)
    show_details(plans, "details-" + review_id)
    st.download_button(
        "📥 파일명·경로 없는 정리안 CSV",
        data=df.to_csv(index=False).encode("utf-8-sig"),
        file_name="school-folder-butler-preview.csv",
        mime="text/csv",
    )
    st.caption(
        "CSV에는 분류, 날짜, 확신도와 판단 근거가 포함됩니다. 공유 전에 확인하세요."
    )
    if count:
        st.warning(
            "실행하면 결과 폴더 안에 파일명과 상대 경로가 담긴 복구 기록이 남습니다. 외부에 공유하지 마세요."
        )
        confirm = st.checkbox(
            f"정리안을 확인했습니다. {count}건을 이동합니다.",
            key="confirm-" + review_id,
        )
        if st.button("✅ 실제 정리 실행", disabled=not confirm) and confirm:
            clear_preview()
            try:
                applied = apply_move_plans(plans)
                st.success(
                    f"{len(applied)}건 이동 완료 · 중복 {duplicates}건은 원래 위치에 남겼습니다."
                )
            except (OSError, ValueError, RuntimeError) as exc:
                show_error(exc)
            st.info(
                "상단의 ‘이전 정리 / 중단된 작업 찾기’에서 복구 기록을 확인할 수 있습니다."
            )
    else:
        st.info("모든 파일이 중복되어 이동할 파일이 없습니다.")
elif "plans" in st.session_state:
    st.info(
        "정리할 일반 파일이 없습니다. 하위 폴더, 숨김 파일과 바로가기는 제외합니다."
    )
elif "runs" in st.session_state:
    st.subheader("되돌리기")
    runs: list[str] = st.session_state["runs"]
    if not runs:
        st.info(
            "현재 폴더에 되돌릴 작업이 없습니다. 예전 버전의 참고용 CSV는 자동 복구할 수 없습니다."
        )
    else:
        selected = st.selectbox(
            "작업 선택 (날짜-시각-기록 번호)",
            runs,
            format_func=lambda name: name.removeprefix(".butler-"),
        )
        if st.button("복구 미리보기"):
            st.session_state.pop("recovery", None)
            try:
                st.session_state["recovery"] = preview_recovery(
                    folder, output_folder, selected
                )
                st.session_state["selected_run"] = selected
                st.session_state["review_id"] = uuid4().hex
            except (OSError, ValueError, RuntimeError) as exc:
                show_error(exc)
        if selected == st.session_state.get("selected_run") and st.session_state.get(
            "recovery"
        ):
            items: list[RecoveryItem] = st.session_state["recovery"]
            recovery_id = st.session_state["review_id"]
            recovery_rows = [
                {
                    "번호": str(i),
                    "분류": item.plan.category,
                    "날짜": item.plan.date_token,
                    "상태": item.status,
                }
                for i, item in enumerate(items, 1)
            ]
            st.dataframe(recovery_rows, hide_index=True)
            show_readable_rows(recovery_rows, "recovery-page-" + recovery_id)
            show_details(
                [item.plan for item in items],
                "recovery-details-" + recovery_id,
                restoring=True,
            )
            st.caption(
                "변경·누락·충돌 항목은 그대로 두고 다른 항목부터 복구합니다. 문제를 확인한 뒤 다시 시도할 수 있습니다."
            )
            consent = st.checkbox(
                "확인했습니다. 가능한 항목을 원래 위치로 되돌립니다.",
                key="undo-" + recovery_id,
            )
            if st.button("되돌리기 실행", disabled=not consent) and consent:
                clear_preview()
                try:
                    results = undo_moves(
                        folder, output_folder, selected, reviewed=items
                    )
                    restored = sum(r.status == "복구 완료" for r in results)
                    unchanged = sum(
                        r.status == "이미 원래 위치에 있음" for r in results
                    )
                    pending = len(results) - restored - unchanged
                    st.success(
                        f"{restored}건 복구 완료 · 이미 원래 위치에 있는 파일 {unchanged}건"
                    )
                    if pending:
                        st.warning(
                            f"{pending}건 보류 · 이전 작업을 다시 찾아 상태를 확인하세요."
                        )
                except (OSError, ValueError, RuntimeError) as exc:
                    show_error(exc)
else:
    st.info(
        "왼쪽 실행 설정에서 경로를 입력하세요. 작은 화면에서는 왼쪽 위 메뉴를 먼저 여세요."
    )

st.link_button("GitHub에서 보기", "https://github.com/jh4334/school-folder-butler")
with st.expander("분류 기준"):
    st.markdown(
        """
        - 날짜는 1900~2099년의 실제 날짜만 사용합니다. 예) 2026-03-02, 2026.3.2, 20260302, 2026년 3월 2일
        - 연도를 줄인 표기, 날짜 범위, 서로 다른 날짜나 잘못된 날짜는 ‘날짜없음’으로 분류합니다.
        - 01_가정통신문: 가정통신문, 안내장, 통신문, 학부모
        - 02_공문: 공문, 교육청, 시행, 접수, 발송
        - 03_예산_지출: 예산, 지출, 품의, 정산, 영수증, 구매
        - 04_회의록: 회의록, 협의회, 회의, 협의, 위원회
        - 05_평가: 평가, 고사, 성적, 채점, 수행평가, 시험
        - 06_학생_생활: 학생, 상담, 생활, 출결, 학적, 보건
        - 99_기타: 위 키워드에 해당하지 않는 파일
        """
    )
