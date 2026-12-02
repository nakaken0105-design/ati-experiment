"""2手法終了後に実施する7件法アンケート。"""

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
    ("satisfaction", "この手法に総合的に満足した"),
)
SCALE = {
    1: "1：全くそう思わない",
    2: "2：そう思わない",
    3: "3：あまりそう思わない",
    4: "4：どちらともいえない",
    5: "5：ややそう思う",
    6: "6：そう思う",
    7: "7：非常にそう思う",
}


st.set_page_config(page_title="アンケート", page_icon="📋", layout="centered")

participant_id = str(st.session_state.get("experiment_participant_id", ""))
if not participant_id:
    st.error("参加者IDを確認できません。実験ポータルから開き直してください。")
    st.stop()

existing = cloud_store.get("questionnaires", participant_id, "post_experiment")
st.title("📋 実施後アンケート")
st.write("手法Aと手法Bについて、それぞれ最も近い数字を選んでください。")
st.caption("1＝全くそう思わない、4＝どちらともいえない、7＝非常にそう思う")

if existing:
    st.success("アンケートは回答済みです。")
    if st.button("完了画面へ", type="primary", use_container_width=True):
        experiment_flow.advance(participant_id, "survey")
        st.rerun()
    st.stop()

with st.form("post_experiment_survey"):
    responses: dict[str, dict[str, int | None]] = {"A": {}, "B": {}}
    for method in ("A", "B"):
        st.header(f"手法{method}")
        for key, statement in ITEMS:
            responses[method][key] = st.radio(
                statement,
                options=list(SCALE),
                index=None,
                format_func=lambda value: SCALE[value],
                horizontal=True,
                key=f"survey_{method}_{key}",
            )

    st.header("手法の比較")
    preference = st.radio(
        "今後も利用したい手法はどちらですか",
        options=list(range(1, 8)),
        index=None,
        format_func=lambda value: {
            1: "1：強くA", 2: "2：A", 3: "3：ややA", 4: "4：同程度",
            5: "5：ややB", 6: "6：B", 7: "7：強くB",
        }[value],
        horizontal=True,
    )
    comment = st.text_area("自由記述（任意）", placeholder="良かった点、改善してほしい点など")
    submitted = st.form_submit_button("回答を送信", type="primary", use_container_width=True)

if submitted:
    missing = [
        f"手法{method}：{statement}"
        for method in ("A", "B")
        for key, statement in ITEMS
        if responses[method][key] is None
    ]
    if preference is None:
        missing.append("今後も利用したい手法")
    if missing:
        st.error(f"未回答の項目が{len(missing)}件あります。すべて回答してください。")
    else:
        payload = {
            "participant_id": participant_id,
            "scale": "7-point Likert",
            "method_a": responses["A"],
            "method_b": responses["B"],
            "preference_a_to_b": preference,
            "comment": comment.strip(),
            "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        cloud_store.upsert("questionnaires", participant_id, "post_experiment", payload)
        experiment_flow.advance(participant_id, "survey")
        st.success("回答を保存しました。")
        st.rerun()
