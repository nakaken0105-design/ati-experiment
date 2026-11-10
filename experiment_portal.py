"""事前テストから事後テストまでを1つのURLで実施する入口。"""

from __future__ import annotations

import runpy
from pathlib import Path

import streamlit as st

import experiment_flow as flow


BASE_DIR = Path(__file__).resolve().parent


def run_app(filename: str) -> None:
    runpy.run_path(str(BASE_DIR / filename), run_name="__main__")


if "experiment_participant_id" not in st.session_state:
    st.set_page_config(page_title="ATI診断実験", page_icon="🧪", layout="centered")
    st.title("🧪 ATI診断システム実験")
    st.write("参加者IDを入力すると、事前テストから事後テストまで順番に進みます。")
    with st.form("experiment_entry"):
        participant_id = flow.normalize_participant_id(
            st.text_input(
                "参加者ID",
                placeholder="例：P001",
                help="研究担当者から指定されたIDを入力してください。氏名は入力しないでください。",
            )
        )
        confirmed = st.checkbox("実験説明を確認し、参加に同意しました")
        submitted = st.form_submit_button("実験を開始・再開", type="primary", use_container_width=True)
    if submitted:
        if not participant_id:
            st.error("参加者IDを入力してください。")
        elif not confirmed:
            st.error("実験説明を確認し、同意欄にチェックしてください。")
        else:
            progress = flow.start_or_resume(participant_id)
            st.session_state.experiment_participant_id = participant_id
            st.session_state.experiment_mode = True
            st.session_state.experiment_stage = progress["stage"]
            st.rerun()
    st.stop()

participant_id = st.session_state.experiment_participant_id
progress = flow.load_progress(participant_id)
if not progress:
    del st.session_state.experiment_participant_id
    st.rerun()

stage = progress["stage"]
st.session_state.experiment_mode = True
st.session_state.experiment_stage = stage
st.session_state.experiment_progress = progress

if stage == "pretest":
    run_app("scordia_reading_diagnosis_app.py")
elif stage in {"condition1", "condition2"}:
    position = 1 if stage == "condition1" else 2
    condition = flow.condition_for(progress, position)
    st.session_state.experiment_condition = condition
    run_app("gptcoach_app.py" if condition == "adaptive" else "gemini_baseline_app.py")
elif stage in {"posttest1", "posttest2"}:
    position = 1 if stage == "posttest1" else 2
    st.session_state.experiment_posttest_form = flow.posttest_for(progress, position)
    run_app("scordia_posttest_app.py")
else:
    st.set_page_config(page_title="実験完了", page_icon="✅", layout="centered")
    st.title("✅ 実験は完了しました")
    st.success("事前テスト、2つの対話条件、2つの事後テストをすべて保存しました。")
    st.write(f"参加者ID：`{participant_id}`")
    st.info("この画面を研究担当者に見せてから、ブラウザを閉じてください。")
