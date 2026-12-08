"""各手法と事後テストの終了直後に実施する7件法アンケート。"""

from __future__ import annotations

from datetime import datetime

import streamlit as st

import cloud_store
import experiment_flow


ITEMS = (
    ("state_fit", "質問は、自分の学習状況に合っていた"),
    ("understanding", "システムは、自分の学習上の特徴を理解していた"),
    ("personalization", "自分に合わせた支援だと感じた"),
    ("usefulness", "提示された学習提案は役に立つと感じた"),
    ("naturalness", "対話は自然であった"),
    ("answerability", "質問には回答しやすかった"),
    ("explanation_clarity", "学習内容の説明は理解しやすかった"),
    (
        "metacognitive_awareness",
        "対話を通して、自分の苦手な点や理解不足に気づくことができた",
    ),
    ("learning_motivation", "この支援によって今後も学習を続けたいと思った"),
    (
        "consistency_trust",
        "対話と学習提案の内容に矛盾がなく、信頼できると感じた",
    ),
    ("satisfaction", "今後もこのシステムを利用したいと思った"),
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

condition_stage = f"condition{position}"
assigned_condition = experiment_flow.condition_for(progress, position)
condition = experiment_flow.stage_selection(
    progress, condition_stage, assigned_condition
)
method_label = experiment_flow.method_label(condition)
posttest_stage = f"posttest{position}"
assigned_posttest = experiment_flow.posttest_for(progress, position)
posttest_form = experiment_flow.stage_selection(
    progress, posttest_stage, assigned_posttest
)
record_key = f"method_{position}"
existing = cloud_store.get("questionnaires", participant_id, record_key)

st.title(f"📋 手法{method_label}についてのアンケート")
st.write("直前に利用した学習支援について、最も近い数字を選んでください。")
st.caption("1＝全くそう思わない、4＝どちらともいえない、7＝非常にそう思う")

if existing:
    st.success(f"手法{method_label}についてのアンケートは回答済みです。")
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
    comment = st.text_area("自由記述（任意）", placeholder="良かった点、改善してほしい点など")
    submitted = st.form_submit_button("回答を送信", type="primary", use_container_width=True)

if submitted:
    missing = [
        statement for key, statement in ITEMS if responses[key] is None
    ]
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
                key: int(value)
                for key, value in responses.items()
                if value is not None
            },
            "comment": comment.strip(),
            "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        cloud_store.upsert("questionnaires", participant_id, record_key, payload)
        experiment_flow.advance(participant_id, stage)
        st.success("回答を保存しました。次のステップへ進みます。")
        st.rerun()
