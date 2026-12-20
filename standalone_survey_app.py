"""手法A・Bの評価アンケートだけを実施するStreamlitアプリ。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

import cloud_store
from survey_config import ITEMS, SCALE


APP_TITLE = "学習支援システム アンケート"
NAMESPACE = "standalone_questionnaires"
LOCAL_RECORD_DIR = Path(__file__).resolve().parent / "standalone_survey_records"


def safe_participant_id(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z_-]", "", value.strip())[:64]


def record_key(method_label: str) -> str:
    return f"method_{method_label}"


def local_record_path(participant_id: str, method_label: str) -> Path:
    return LOCAL_RECORD_DIR / participant_id / f"{record_key(method_label)}.json"


def load_response(participant_id: str, method_label: str) -> dict[str, Any] | None:
    try:
        stored = cloud_store.get(NAMESPACE, participant_id, record_key(method_label))
        if isinstance(stored, dict):
            return stored
    except Exception as exc:
        st.warning(f"保存済み回答をクラウドから確認できませんでした: {exc}")

    path = local_record_path(participant_id, method_label)
    if not path.exists():
        return None
    try:
        with path.open(encoding="utf-8") as file:
            value = json.load(file)
        return value if isinstance(value, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def save_response(payload: dict[str, Any]) -> bool:
    participant_id = str(payload["participant_id"])
    method_label = str(payload["method_label"])
    path = local_record_path(participant_id, method_label)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
        file.write("\n")

    if not cloud_store.is_configured():
        return False
    cloud_store.upsert(NAMESPACE, participant_id, record_key(method_label), payload)
    return True


def return_to_entry() -> None:
    st.session_state.pop("standalone_survey_participant_id", None)
    st.session_state.pop("standalone_survey_method", None)
    st.rerun()


st.set_page_config(page_title=APP_TITLE, page_icon="📋", layout="wide")

participant_id = str(st.session_state.get("standalone_survey_participant_id", ""))
method_label = str(st.session_state.get("standalone_survey_method", ""))

if not participant_id or method_label not in {"A", "B"}:
    st.title(f"📋 {APP_TITLE}")
    st.write("直前に利用した手法について回答してください。")

    with st.form("standalone_survey_entry"):
        raw_id = st.text_input(
            "参加者ID",
            placeholder="例：P001",
            help="氏名ではなく、研究担当者から指定されたIDを入力してください。",
        )
        selected_method = st.radio(
            "評価する手法",
            options=("A", "B"),
            format_func=lambda value: f"手法{value}",
            horizontal=True,
        )
        confirmed = st.checkbox("直前に利用した手法を確認しました")
        started = st.form_submit_button(
            "アンケートを開始", type="primary", use_container_width=True
        )

    if started:
        normalized = safe_participant_id(raw_id)
        if not normalized:
            st.error("参加者IDを半角英数字で入力してください。")
        elif not confirmed:
            st.error("確認欄にチェックしてください。")
        else:
            st.session_state["standalone_survey_participant_id"] = normalized
            st.session_state["standalone_survey_method"] = selected_method
            st.rerun()
    st.stop()

existing = load_response(participant_id, method_label)

st.title(f"📋 手法{method_label}についてのアンケート")
st.caption(f"参加者ID：{participant_id}")
st.write("直前に利用した学習支援について、最も近い数字を選んでください。")
st.info("1＝全くそう思わない　　4＝どちらともいえない　　7＝非常にそう思う")

if existing:
    st.success(f"手法{method_label}についてのアンケートは回答済みです。")
    if st.button("別の手法のアンケートへ", type="primary", use_container_width=True):
        return_to_entry()
    st.stop()

with st.form(f"standalone_method_{method_label}"):
    responses: dict[str, int | None] = {}
    for key, statement in ITEMS:
        responses[key] = st.radio(
            statement,
            options=SCALE,
            index=None,
            format_func=str,
            horizontal=True,
            key=f"standalone_{participant_id}_{method_label}_{key}",
        )
        st.divider()

    comment = st.text_area(
        "自由記述（任意）",
        placeholder="良かった点、改善してほしい点など",
    )
    submitted = st.form_submit_button(
        "回答を送信", type="primary", use_container_width=True
    )

if submitted:
    missing = [statement for key, statement in ITEMS if responses[key] is None]
    if missing:
        st.error(f"未回答の項目が{len(missing)}件あります。すべて回答してください。")
    else:
        payload = {
            "participant_id": participant_id,
            "method_label": method_label,
            "app_mode": "standalone_survey",
            "scale": "7-point Likert",
            "responses": {
                key: int(value)
                for key, value in responses.items()
                if value is not None
            },
            "comment": comment.strip(),
            "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        try:
            cloud_saved = save_response(payload)
        except Exception as exc:
            st.error(f"回答をクラウドへ保存できませんでした: {exc}")
        else:
            if cloud_saved:
                st.success("回答を保存しました。ご協力ありがとうございました。")
            else:
                st.warning(
                    "回答はローカルに保存しましたが、Supabaseが未設定のため、"
                    "ブラウザ版の永続保存は行われていません。"
                )
            st.balloons()
            if st.button("別の手法のアンケートへ", use_container_width=True):
                return_to_entry()

