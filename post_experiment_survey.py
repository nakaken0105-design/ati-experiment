"""各手法の終了直後に実施する7件法アンケート。"""

from __future__ import annotations

from datetime import datetime

import streamlit as st

import cloud_store
import experiment_flow


ITEMS = (
    ("state_fit", "質問は、私の学習状況に合っていた"),
    ("understanding", "システムは、私の学習上の特徴を理解していた"),
    ("personalization", "自分に合わせた支援だと感じた"),
    ("usefulness", "提示された学習提案は役に立つと感じた"),
    ("naturalness", "対話は自然であった"),
    ("answerability", "質問には回答しやすかった"),
    ("satisfaction", "今回の学習支援に総合的に満足した"),
)
SCALE = tuple(range(1, 8))


st.set_page_config(page_title="アンケート", page_icon="📋", layout="wide")

participant_id = str(st.session_state.get("experiment_participant_id", ""))
stage = str(st.session_state.get("experiment_stage", ""))
position = int(st.session_state.get("experiment_survey_position", 1))
if not participant_id or stage not in {"survey1", "survey2"}:
    st.error("実験の進行状況を確認できません。実験ポータルから開き直してください。")
    st.stop()

progress = experiment_flow.load_progress(participant_id)
if not progress:
    st.error("実験進行記録が見つかりません。")
    st.stop()

condition = experiment_flow.condition_for(progress, position)
method_label = experiment_flow.method_label(condition)
posttest_form = experiment_flow.posttest_for(progress, position)
record_key = f"method_{position}"
existing = cloud_store.get("questionnaires", participant_id, record_key)

st.title(f"📋 第{position}回の学習支援についてのアンケート")
st.write("直前に利用した学習支援について、最も近い数字を選んでください。")
st.caption("1＝全くそう思わない、4＝どちらともいえない、7＝非常にそう思う")

header = st.columns([4, 1, 1, 1, 1, 1, 1, 1])
header[0].markdown("**評価項目**")
for index, value in enumerate(SCALE, 1):
    header[index].markdown(f"**{value}**")

if existing:
    st.success("この学習支援についてのアンケートは回答済みです。")
    if st.button("次のステップへ", type="primary", use_container_width=True):
        experiment_flow.advance(participant_id, stage)
        st.rerun()
    st.stop()

with st.form(f"method_survey_{position}"):
    responses: dict[str, int | None] = {}
    for key, statement in ITEMS:
        responses[key] = st.radio(
            statement,
            options=SCALE,
            index=None,
            format_func=str,
            horizontal=True,
            key=f"survey_{position}_{key}",
        )
        st.divider()

    comparison = None
    if position == 2:
        st.subheader("2種類の学習支援の比較")
        st.caption("1＝1回目を強く希望、4＝同程度、7＝2回目を強く希望")
        comparison = st.radio(
            "今後も利用したい学習支援はどちらですか",
            options=SCALE,
            index=None,
            format_func=str,
            horizontal=True,
            key="survey_method_preference",
        )

    comment = st.text_area(
        "自由記述（任意）", placeholder="良かった点、改善してほしい点など"
    )
    submitted = st.form_submit_button(
        "回答を送信", type="primary", use_container_width=True
    )

if submitted:
    missing = [statement for key, statement in ITEMS if responses[key] is None]
    if position == 2 and comparison is None:
        missing.append("今後も利用したい学習支援")
    if missing:
        st.error(f"未回答の項目が{len(missing)}件あります。すべて回答してください。")
    else:
        payload = {
            "participant_id": participant_id,
            "order": position,
            "condition": condition,
            "method_label": method_label,
            "posttest_form": posttest_form,
            "condition_order": list(progress["sequence"]["conditions"]),
            "posttest_order": list(progress["sequence"]["posttests"]),
            "scale": "7-point Likert",
            "responses": {
                key: int(value) for key, value in responses.items() if value is not None
            },
            "preference_first_to_second": comparison,
            "comment": comment.strip(),
            "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        cloud_store.upsert("questionnaires", participant_id, record_key, payload)
        experiment_flow.advance(participant_id, stage)
        st.success("回答を保存しました。次のステップへ進みます。")
        st.rerun()
