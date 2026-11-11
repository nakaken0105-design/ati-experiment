"""事前テストから事後テストまでを1つのURLで実施する入口。"""

from __future__ import annotations

import runpy
from pathlib import Path

import streamlit as st

import experiment_flow as flow


BASE_DIR = Path(__file__).resolve().parent


def run_app(filename: str) -> None:
    runpy.run_path(str(BASE_DIR / filename), run_name="__main__")


def launch_gate(stage: str, title: str, description: str) -> None:
    """各条件へ移る前に、参加者が切替を確認する画面を表示する。"""
    key = f"experiment_launch_{stage}"
    if st.session_state.get(key):
        return
    st.set_page_config(page_title=title, page_icon="▶️", layout="centered")
    st.title(title)
    st.info(description)
    if st.button(f"{title}を開始", type="primary", use_container_width=True):
        st.session_state[key] = True
        st.rerun()
    st.stop()


if "experiment_participant_id" not in st.session_state:
    st.set_page_config(page_title="ATI学習支援システム", page_icon="🧪", layout="centered")
    st.title("🧪 ATI学習支援システム")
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
    method = flow.method_label(condition)
    launch_gate(
        stage,
        f"手法{method}",
        f"これから手法{method}による学習診断を行います。準備ができたら開始してください。",
    )
    st.session_state.experiment_condition = condition
    st.session_state.experiment_method_label = method
    run_app("gptcoach_app.py" if condition == "adaptive" else "gemini_baseline_app.py")
elif stage in {"posttest1", "posttest2"}:
    position = 1 if stage == "posttest1" else 2
    form = flow.posttest_for(progress, position)
    form_label = flow.posttest_label(form)
    launch_gate(
        stage,
        f"事後テスト{form_label}",
        f"これから事後テスト{form_label}（20問）を行います。準備ができたら開始してください。",
    )
    st.session_state.experiment_posttest_form = form
    run_app("scordia_posttest_app.py")
elif stage == "survey":
    run_app("post_experiment_survey.py")
else:
    st.set_page_config(page_title="実験完了", page_icon="✅", layout="centered")
    st.title("✅ 実験は完了しました")
    st.success("事前テスト、手法A・B、事後テストα・β、アンケートをすべて保存しました。")
    st.write(f"参加者ID：`{participant_id}`")
    st.info("この画面を研究担当者に見せてから、ブラウザを閉じてください。")
