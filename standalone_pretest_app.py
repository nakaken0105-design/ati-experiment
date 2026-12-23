"""参加者IDの入力後、既存の事前テストだけを実施する単体アプリ。"""

from __future__ import annotations

import runpy
from pathlib import Path

import streamlit as st


BASE_DIR = Path(__file__).resolve().parent

# 既存ポータルの進行状態には接続せず、事前テスト単体として動作させる。
st.session_state["experiment_mode"] = False
st.session_state["standalone_pretest_mode"] = True
st.session_state.pop("experiment_participant_id", None)
st.session_state.pop("experiment_stage", None)

runpy.run_path(
    str(BASE_DIR / "scordia_reading_diagnosis_app.py"),
    run_name="__main__",
)
