from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from organizer import apply_move_plans, build_move_plans, plans_to_rows, write_undo_log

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
        background: linear-gradient(135deg, #3182f6, #5eead4);
        padding: 28px 32px;
        border-radius: 24px;
        color: white;
        box-shadow: 0 18px 40px rgba(49,130,246,.20);
        margin-bottom: 18px;
    }
    .hero h1 { margin: 0; font-size: 2.25rem; color: white; }
    .hero p { margin: 10px 0 0 0; font-size: 1.05rem; opacity: .95; }
    .metric-card {
        background: white;
        border: 1px solid #e5e7eb;
        border-radius: 18px;
        padding: 18px;
        box-shadow: 0 10px 24px rgba(15,23,42,.06);
    }
    .metric-card .label { color: #64748b; font-size: .9rem; }
    .metric-card .value { color: #0f172a; font-size: 1.8rem; font-weight: 800; }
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

with st.sidebar:
    st.header("실행 설정")
    folder_text = st.text_input(
        "정리할 폴더 경로",
        value=str(Path.home() / "Downloads"),
        help="예: /home/user/Downloads 또는 /mnt/c/Users/사용자명/Downloads",
    )
    output_folder = st.text_input("정리 결과 폴더명", value="정리완료")
    st.caption("먼저 미리보기만 만들고, 확인 후 실제 이동합니다.")

folder = Path(folder_text).expanduser()

st.markdown(
    "<div class='privacy'>🔒 모든 처리는 내 컴퓨터 안에서만 실행됩니다. 파일 내용은 업로드되지 않고, 파일명 기준으로만 분류합니다.</div>",
    unsafe_allow_html=True,
)

col1, col2 = st.columns([1, 1])
with col1:
    scan_clicked = st.button("🔎 폴더 스캔 / 정리안 미리보기", type="primary", use_container_width=True)
with col2:
    st.link_button("GitHub에서 보기", "https://github.com/jh4334/school-folder-butler", use_container_width=True)

if scan_clicked:
    try:
        st.session_state["plans"] = build_move_plans(folder, output_folder=output_folder)
        st.session_state["last_error"] = ""
    except Exception as exc:  # UI boundary: show friendly message
        st.session_state["plans"] = []
        st.session_state["last_error"] = str(exc)

if st.session_state.get("last_error"):
    st.error(st.session_state["last_error"])

plans = st.session_state.get("plans", [])
rows = plans_to_rows(plans)

a, b, c = st.columns(3)
with a:
    st.markdown(f"<div class='metric-card'><div class='label'>스캔 파일</div><div class='value'>{len(rows)}</div></div>", unsafe_allow_html=True)
with b:
    st.markdown(f"<div class='metric-card'><div class='label'>분류 유형</div><div class='value'>{len(set(r['분류'] for r in rows)) if rows else 0}</div></div>", unsafe_allow_html=True)
with c:
    no_date = sum(1 for r in rows if r["날짜"] == "날짜없음")
    st.markdown(f"<div class='metric-card'><div class='label'>날짜 미확인</div><div class='value'>{no_date}</div></div>", unsafe_allow_html=True)

st.subheader("정리안 미리보기")
if rows:
    df = pd.DataFrame(rows)
    st.dataframe(df, use_container_width=True, hide_index=True)

    csv_bytes = df.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "📥 정리안 CSV 다운로드",
        data=csv_bytes,
        file_name="school-folder-butler-preview.csv",
        mime="text/csv",
    )

    st.warning("아래 버튼을 누르면 실제 파일이 이동됩니다. 이동 전 표의 '이동 후' 위치를 확인하세요.")
    confirm = st.checkbox("확인했습니다. 실제 파일을 이동합니다.")
    if st.button("✅ 실제 정리 실행", disabled=not confirm, use_container_width=True):
        applied = apply_move_plans(plans)
        log_path = folder / output_folder / f"undo-log-{datetime.now().strftime('%Y%m%d-%H%M%S')}.csv"
        write_undo_log(applied, log_path)
        st.success(f"정리 완료! 되돌림 참고 로그: {log_path}")
        st.session_state["plans"] = []
else:
    st.info("왼쪽에서 폴더 경로를 확인한 뒤 '폴더 스캔 / 정리안 미리보기'를 누르세요.")

with st.expander("분류 기준"):
    st.markdown(
        """
        - 01_가정통신문: 가정통신문, 안내장, 통신문, 학부모
        - 02_공문: 공문, 교육청, 시행, 접수, 발송
        - 03_예산_지출: 예산, 지출, 품의, 정산, 영수증, 구매
        - 04_회의록: 회의록, 협의회, 회의, 협의, 위원회
        - 05_평가: 평가, 고사, 성적, 채점, 수행평가, 시험
        - 06_학생_생활: 학생, 상담, 생활, 출결, 학적, 보건
        - 99_기타: 위 키워드에 해당하지 않는 파일
        """
    )
