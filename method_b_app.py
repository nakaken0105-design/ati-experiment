"""手法B：ATIを用いず、対話履歴から直接学習方略を生成するベースライン。

質問数、使用モデル、Closing確認、学習提案の構成は手法Aとそろえる。
中核適性の推定、適性―処遇対応規則、処遇選択、学習者グラフは使用しない。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

import cloud_store
from dialogue_clarification import clarification_response
from openai_provider import openai_json


APP_TITLE = "TOEIC学習方略支援（手法B）"
METHOD_LABEL = "B"
QUESTION_COUNT = 15
OPENING_QUESTIONS = 4
RECORD_NAMESPACE = "method_b_sessions"
RECORD_KEY = "latest"
LOCAL_RECORD_DIR = Path(__file__).resolve().parent / "method_b_records"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def safe_participant_id(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_-]", "", value.strip())
    return cleaned[:64]


def local_record_path(participant_id: str) -> Path:
    return LOCAL_RECORD_DIR / safe_participant_id(participant_id) / "session.json"


def save_record(record: dict[str, Any]) -> None:
    record["updated_at"] = now_iso()
    participant_id = record["participant_id"]
    path = local_record_path(participant_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(record, file, ensure_ascii=False, indent=2)
        file.write("\n")

    try:
        cloud_store.upsert(RECORD_NAMESPACE, participant_id, RECORD_KEY, record)
    except Exception as exc:
        st.warning(f"クラウドへの記録保存に失敗しました。ローカルには保存済みです: {exc}")


def load_record(participant_id: str) -> dict[str, Any] | None:
    try:
        cloud = cloud_store.get(RECORD_NAMESPACE, participant_id, RECORD_KEY)
        if isinstance(cloud, dict):
            cloud.setdefault("clarifications", [])
            return cloud
    except Exception as exc:
        st.warning(f"クラウドの記録を読み込めませんでした。ローカル記録を確認します: {exc}")

    path = local_record_path(participant_id)
    if not path.exists():
        return None
    try:
        with path.open(encoding="utf-8") as file:
            value = json.load(file)
        if isinstance(value, dict):
            value.setdefault("clarifications", [])
            return value
        return None
    except (OSError, json.JSONDecodeError):
        return None


def compact_dialogue(dialogue: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {
            "phase": str(item.get("phase", "")),
            "question": str(item.get("question", "")),
            "answer": str(item.get("answer", "")),
        }
        for item in dialogue
    ]


def question_message(acknowledgement: str, question: str) -> str:
    return "\n\n".join(part for part in (acknowledgement, question) if part)


def string_list(value: Any, limit: int = 8) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()][:limit]


def no_change_requested(feedback: str) -> bool:
    normalized = re.sub(r"[\s。、．！!？?]", "", feedback)
    return normalized in {
        "なし",
        "変更なし",
        "特になし",
        "特にありません",
        "ありません",
        "このままでよい",
        "このままで大丈夫",
        "大丈夫",
    }


def generate_next_question(
    dialogue: list[dict[str, Any]],
    next_number: int,
) -> dict[str, str]:
    phase = "Opening" if next_number <= OPENING_QUESTIONS else "Body"
    prompt = f"""あなたは一般的なGPT学習アシスタントです。
TOEIC全体を対象に、目標達成までの学習方略を一緒に設計してください。
今は{phase}で、次は全{QUESTION_COUNT}問中の{next_number}問目です。

この条件では、特定の診断理論、固定された適性軸、適性レベル、
適性―処遇対応規則、規則ベースの処遇選択、学習者グラフを使用しません。
会話履歴を直接読み、通常のGPTとして次の質問を生成してください。

対話履歴:
{json.dumps(compact_dialogue(dialogue), ensure_ascii=False)}

条件:
- 問題を解かせたり、英語問題を出題したりしない。
- 一度に尋ねる中心事項は1つにし、簡潔で回答しやすい質問にする。
- 既に答えた内容を繰り返して確認しない。
- 「～という理解で合っていますか」だけの質問はしない。
- ニックネームや氏名は聞かない。
- Openingでは目標、期限、現在水準、利用可能時間、得意・苦手を優先する。
- Bodyでは、学習方略の作成に必要な「普段の学習方法」を優先し、次の内容を未確認のものから尋ねる。
  1. 語彙や文法の学習方法
  2. 英語以外の科目・資格・技能を学ぶときの普段の方法
  3. 問題を間違えたときの対応
  4. 復習の頻度と方法
  5. 理解度を確認する方法
  6. 学習上の困りごと、継続を妨げる要因
- 15問の中で上記6項目をそれぞれ確認し、同じ内容を言い換えて繰り返さない。
- 英語以外の学習経験も「普段の学習方法」の一部として扱う。大学の科目、資格勉強、プログラミング、技能習得などから、理解・暗記・復習・自己確認・継続の方法を尋ねる。経験がなければ「特になし」と答えられる質問にする。
- 英語学習と英語以外の学習を一問でまとめて尋ねず、一度に一つの中心事項を守る。
- 回答方法が分かりにくい質問に限り、「例えば、～のように教えてください」と短い例を自然に含める。
- 回答方法が明らかな質問には例を付けない。
- 対話履歴が空の場合、acknowledgementは空文字にする。
- 最後の質問でも「次の質問」とは書かない。

JSONのみ返してください。
{{
  "acknowledgement":"直前の回答を受け止める1文。不要なら空文字",
  "question":"次の質問1つ"
}}
"""
    result = openai_json(prompt)
    if not isinstance(result, dict):
        raise RuntimeError("次の質問の応答形式が正しくありません。")
    acknowledgement = str(result.get("acknowledgement", "")).strip()
    question = str(result.get("question", "")).strip()
    if not question:
        raise RuntimeError("次の質問が空でした。")
    return {"acknowledgement": acknowledgement, "question": question}


def generate_closing_summary(record: dict[str, Any]) -> list[str]:
    prompt = f"""あなたは一般的なGPT学習アシスタントです。
15問の対話が終了したため、Closingとして方針案の短いまとめだけを作成してください。
この段階では、詳細な学習提案、期間別ロードマップ、週間表、学習手順は生成しないでください。

この条件では、特定の診断理論、固定された適性軸、適性レベル、
適性―処遇対応規則、規則ベースの処遇選択、学習者グラフを使用しません。
対話履歴を直接読んでまとめてください。

対話履歴:
{json.dumps(compact_dialogue(record.get('dialogue', [])), ensure_ascii=False)}

条件:
- 3～5文で、目標と期限、現在の状況、利用可能な学習量、優先する内容、進め方の大枠をまとめる。
- 利用者が修正の要否を判断できる具体性は持たせるが、詳細な学習提案にはしない。
- 対話で確認できていない事実を作らない。不明な情報は断定しない。
- 診断理論や内部処理に関する名称を書かない。
- 利用者への質問文や入力案内は含めない。
- 各文を独立した配列要素にする。

JSONのみ返してください。
{{"closing_summary":["まとめ1","まとめ2","まとめ3"]}}
"""
    result = openai_json(prompt)
    if not isinstance(result, dict):
        raise RuntimeError("Closingの応答形式が正しくありません。")
    summary = string_list(result.get("closing_summary"), limit=5)
    if not summary:
        raise RuntimeError("Closingが空でした。")
    return summary


def generate_learning_proposal(
    record: dict[str, Any],
    requested_change: str = "",
) -> dict[str, Any]:
    closing_summary = string_list(record.get("closing_summary"), limit=5)
    change_context = (
        f"Closingに対する利用者からの変更希望:\n{requested_change}\n"
        if requested_change
        else "利用者はClosingの方針案について変更なしと回答しました。\n"
    )
    prompt = f"""あなたは一般的なGPT学習アシスタントです。
15問の対話履歴を直接読み、目標期限までの個別学習方略を作成してください。
対象はTOEIC Listening/Readingの全Partです。

この条件では、特定の診断理論、固定された適性軸、適性レベル、
適性―処遇対応規則、規則ベースの処遇選択、学習者グラフを使用しません。
通常のGPTとして、会話履歴と利用者の変更希望から自由に判断してください。

対話履歴:
{json.dumps(compact_dialogue(record.get('dialogue', [])), ensure_ascii=False)}

Closingで提示した方針案:
{json.dumps(closing_summary, ensure_ascii=False)}

{change_context}

条件:
- 目標、期限、現在水準、使える時間、弱点、継続上の制約を結び付ける。
- TOEIC全Partを均等に並べず、目標達成への寄与と本人の課題から優先順位を付ける。
- 期間別ロードマップと、頻度・1回の時間・学習内容が分かる週間計画を示す。
- 1回の学習手順、進捗の測定方法、計画を変更する条件を示す。
- 何を、いつ、なぜ、どのように行うかを具体化するが、その英字ラベルは本文に書かない。
- 実行後に何を記録し、どう評価し、どの条件で方略を修正するかを示す。
- 「頑張る」「復習する」「問題を解く」だけの曖昧な指示で終わらせない。
- 教材名を捏造しない。不明なら「公式問題集」「単語教材」など種類で示す。
- 問題、クイズ、例題、解答解説は作らない。
- スコア上昇を保証しない。
- 日本語のMarkdownで、本人がそのまま実行できる具体性を持たせる。
- 箇条書きを連続させず、現状、理由、方針はそれぞれ2～4文の短い文章で説明する。手順などは箇条書きでも構わない
- 項目の比較や予定は必要に応じてMarkdown表にまとめる。
- 重要な結論を各節の最初に置き、同じ説明を繰り返さない。
- 変更希望がある場合は具体的に反映し、矛盾する場合は実行可能な代案を示す。

本文の見出し名、節数、順序は固定しません。対話内容と提案量に応じて、
利用者が読みやすく実行しやすい構成を選んでください。ただし、次の情報は本文中に含めてください。
- 目標・期限と現在の状況
- 方略を提案する理由と優先する学習内容
- 目標期限までの期間別の進め方と、現実的な週間計画
- 1回の学習を進める具体的な手順
- 記録する内容、進捗の判断基準、計画を修正する条件
- 今日または次の学習日に最初に行うこと
- 情報不足による仮定がある場合は、その事実

JSONのみ返してください。
{{"report":"読みやすく構成したMarkdown本文"}}
"""
    result = openai_json(prompt)
    if not isinstance(result, dict):
        raise RuntimeError("学習提案の応答形式が正しくありません。")
    report = str(result.get("report", "")).strip()
    if not report:
        raise RuntimeError("学習提案が空でした。")
    return {"closing_summary": closing_summary, "report": report}


def new_record(participant_id: str) -> dict[str, Any]:
    generated = generate_next_question([], 1)
    first_question = generated["question"]
    first_message = question_message(generated["acknowledgement"], first_question)
    started_at = now_iso()
    return {
        "schema_version": 1,
        "participant_id": participant_id,
        "method_label": METHOD_LABEL,
        "generation_mode": "direct_dialogue_without_ati",
        "status": "dialogue",
        "question_limit": QUESTION_COUNT,
        "answered_questions": 0,
        "current_question": first_question,
        "messages": [{"role": "assistant", "content": first_message, "kind": "question"}],
        "dialogue": [],
        "clarifications": [],
        "closing_summary": [],
        "closing_feedback": "",
        "final_strategy": None,
        "started_at": started_at,
        "updated_at": started_at,
        "completed_at": None,
    }


def closing_summary_markdown(summary: list[str]) -> str:
    return "  \n\n".join(string_list(summary, limit=5))


def append_assistant(record: dict[str, Any], content: str, kind: str) -> None:
    record["messages"].append({"role": "assistant", "content": content, "kind": kind})


def process_dialogue_answer(record: dict[str, Any], answer: str) -> None:
    question = record["current_question"]
    clarification = clarification_response(question, answer, openai_json)
    if clarification is not None:
        rephrased = clarification["rephrased_question"]
        record.setdefault("clarifications", []).append({
            "after_answered_questions": int(record["answered_questions"]),
            "question": question,
            "user_question": answer,
            "reply": clarification["reply"],
            "rephrased_question": rephrased,
            "recorded_at": now_iso(),
        })
        record["messages"].append({
            "role": "user", "content": answer, "kind": "clarification_question"
        })
        record["current_question"] = rephrased
        append_assistant(
            record,
            question_message(clarification["reply"], rephrased),
            "clarification_answer",
        )
        return

    answered_number = int(record["answered_questions"]) + 1
    phase = "opening" if answered_number <= OPENING_QUESTIONS else "body"
    dialogue = [
        *record["dialogue"],
        {
            "number": answered_number,
            "phase": phase,
            "question": record["current_question"],
            "answer": answer,
            "answered_at": now_iso(),
        },
    ]

    record["messages"].append({"role": "user", "content": answer, "kind": "answer"})
    record["dialogue"] = dialogue
    record["answered_questions"] = answered_number

    if answered_number >= QUESTION_COUNT:
        record["closing_summary"] = generate_closing_summary(record)
        record["status"] = "closing_feedback"
        record["current_question"] = ""
        append_assistant(
            record,
            "ここまでの対話を踏まえ、学習方針を次のようにまとめます。\n\n"
            + closing_summary_markdown(record["closing_summary"]),
            "closing",
        )
        append_assistant(
            record,
            "このまとめに変更したい点があれば入力してください。\n\n"
            "変更がなければ「変更なし」と入力してください。\n\n"
            "回答後に学習提案を生成します。",
            "closing_feedback_request",
        )
        return

    generated = generate_next_question(dialogue, answered_number + 1)
    record["current_question"] = generated["question"]
    append_assistant(
        record,
        question_message(generated["acknowledgement"], generated["question"]),
        "question",
    )


def process_closing_feedback(record: dict[str, Any], feedback: str) -> None:
    requested_change = "" if no_change_requested(feedback) else feedback
    proposal = generate_learning_proposal(record, requested_change)
    heading = (
        "Closingへの変更点を反映した学習提案です。"
        if requested_change
        else "確認した内容に基づく学習提案です。"
    )
    record["messages"].append(
        {"role": "user", "content": feedback, "kind": "closing_feedback"}
    )
    record["closing_feedback"] = feedback
    record["final_strategy"] = proposal
    record["status"] = "complete"
    record["completed_at"] = now_iso()
    append_assistant(
        record,
        heading
        + "\n\n"
        + proposal["report"]
        + "\n\n手法Bはこれで終了です。お疲れさまでした。"
        + "\n\n続いて、手法Bのアンケートに回答してください。",
        "final_strategy",
    )


def render_messages(record: dict[str, Any]) -> None:
    for message in record.get("messages", []):
        if message.get("kind") == "final_strategy":
            st.markdown(
                '<div id="method-b-final-strategy" style="scroll-margin-top: 1rem;"></div>',
                unsafe_allow_html=True,
            )
        with st.chat_message(message.get("role", "assistant")):
            st.markdown(str(message.get("content", "")))


def scroll_to_final_strategy() -> None:
    components.html(
        """
        <script>
        setTimeout(() => {
          const target = window.parent.document.getElementById('method-b-final-strategy');
          if (target) target.scrollIntoView({behavior: 'smooth', block: 'start'});
        }, 250);
        </script>
        """,
        height=0,
    )


def configure_error_context(participant_id: str) -> None:
    st.session_state["experiment_participant_id"] = participant_id
    st.session_state["experiment_stage"] = "method_b"
    st.session_state["experiment_condition"] = "direct_strategy_dialogue"
    st.session_state["experiment_method_label"] = METHOD_LABEL


def entry_screen() -> None:
    st.title(APP_TITLE)
    st.write(
        "対話を通して、TOEICの目標・期限・学習状況・利用できる時間を整理し、"
        "目標達成に向けた学習方略を作成します。英語問題のテストや演習は行いません。"
    )
    with st.form("method_b_entry"):
        raw_id = st.text_input("参加者ID", placeholder="例：P001")
        consent = st.checkbox("実験説明を確認し、手法Bの実施に同意しました")
        submitted = st.form_submit_button("手法Bを開始・再開", use_container_width=True)

    if not submitted:
        return
    participant_id = safe_participant_id(raw_id)
    if not participant_id:
        st.error("参加者IDを半角英数字で入力してください。")
        return
    if not consent:
        st.error("実験説明を確認し、同意欄にチェックしてください。")
        return

    record = load_record(participant_id)
    if record is None:
        configure_error_context(participant_id)
        with st.spinner("最初の質問を生成しています…"):
            record = new_record(participant_id)
        save_record(record)
    st.session_state["method_b_record"] = record
    configure_error_context(participant_id)
    st.rerun()


def app() -> None:
    st.set_page_config(page_title=APP_TITLE, page_icon="🧭", layout="centered")
    if "method_b_record" not in st.session_state:
        entry_screen()
        return

    record = st.session_state["method_b_record"]
    configure_error_context(record["participant_id"])

    st.title(APP_TITLE)
    st.caption(
        f"参加者ID: {record['participant_id']} ・ 質問 {record['answered_questions']}/{record['question_limit']}"
    )
    render_messages(record)
    if st.session_state.pop("method_b_scroll_to_final", False):
        scroll_to_final_strategy()

    retry = st.session_state.get("method_b_retry_input", "")
    if retry:
        st.warning("直前の入力処理が完了していません。下のボタンで同じ入力を再試行できます。")
        if st.button("同じ入力で再試行", use_container_width=True):
            try:
                with st.spinner("応答を生成しています…"):
                    if record["status"] == "dialogue":
                        process_dialogue_answer(record, retry)
                    elif record["status"] == "closing_feedback":
                        process_closing_feedback(record, retry)
                st.session_state.pop("method_b_retry_input", None)
                save_record(record)
                if record["status"] == "complete":
                    st.session_state["method_b_scroll_to_final"] = True
                st.rerun()
            except Exception as exc:
                st.error(f"応答を生成できませんでした: {exc}")
        return

    if record["status"] == "dialogue":
        user_input = st.chat_input("回答を入力してください")
    elif record["status"] == "closing_feedback":
        user_input = st.chat_input("Closingへの変更点、または「変更なし」を入力してください")
    else:
        user_input = None

    if user_input and user_input.strip():
        answer = user_input.strip()
        try:
            spinner_text = "回答を整理しています…"
            if record["status"] == "closing_feedback":
                spinner_text = "学習提案を生成しています…"
            elif int(record["answered_questions"]) + 1 >= QUESTION_COUNT:
                spinner_text = "Closingを生成しています…"
            with st.spinner(spinner_text):
                if record["status"] == "dialogue":
                    process_dialogue_answer(record, answer)
                else:
                    process_closing_feedback(record, answer)
            save_record(record)
            if record["status"] == "complete":
                st.session_state["method_b_scroll_to_final"] = True
            st.rerun()
        except Exception as exc:
            st.session_state["method_b_retry_input"] = answer
            st.error(f"応答を生成できませんでした: {exc}")

    if record["status"] == "complete" and record.get("final_strategy"):
        st.success("手法Bは終了しました。お疲れさまでした。")
        markdown = record["final_strategy"]["report"]
        st.download_button(
            "最終学習方略をダウンロード",
            data=markdown,
            file_name=f"method_b_strategy_{record['participant_id']}.md",
            mime="text/markdown",
            use_container_width=True,
        )


if __name__ == "__main__":
    app()
