"""比較実験用：構造化ATI推定を行わない通常Gemini対話版。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import streamlit as st

import cloud_store
import experiment_flow
import learner_graph
import learning_material_ui
from learner_graph import gemini_json, read_json, write_json
from pretest_integration import enriched_pretest_result, normalize_participant_id
from report import (
    build_practice_section,
    generate_guided_explanations,
    load_practice_bank,
    part5_candidates,
    select_practice,
)


BASE_DIR = Path(__file__).parent
RECORDS_DIR = BASE_DIR / "gemini_baseline_records"
INDEX_FILE = RECORDS_DIR / "index.json"
GEMINI_DIALOGUE_TURNS = 15
GEMINI_CLOSING_TURNS = 1
GEMINI_TOTAL_TURNS = GEMINI_DIALOGUE_TURNS + GEMINI_CLOSING_TURNS


def blank_state() -> dict:
    return {
        "participant_id": "",
        "pretest_result": None,
        "started": False,
        "complete": False,
        "messages": [],
        "dialogue": [],
        "pending_question": None,
        "closing_pending": False,
        "report": None,
        "lesson_report": None,
        "selected_problem_ids": [],
        "practice_reason": "",
        "practice_guided_explanations": {},
        "material_page": "lesson",
        "practice_answers": {},
        "practice_score": 0,
        "practice_submitted": False,
        "report_generation_pending": False,
        "past_diagnoses": [],
    }


def state() -> dict:
    if "gemini_baseline" not in st.session_state:
        st.session_state.gemini_baseline = blank_state()
    for key, default in blank_state().items():
        st.session_state.gemini_baseline.setdefault(key, default)
    return st.session_state.gemini_baseline


def safe_id(value: str) -> str:
    return normalize_participant_id(value)


def record_path(participant_id: str) -> Path:
    return RECORDS_DIR / safe_id(participant_id) / "session.json"


def load_index() -> dict:
    return read_json(INDEX_FILE, {"participants": {}})


def save_state(data: dict) -> None:
    participant_id = safe_id(data.get("participant_id", ""))
    if not participant_id:
        return
    path = record_path(participant_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, data)
    cloud_store.upsert("gemini_sessions", participant_id, "session", data)
    index = load_index()
    index.setdefault("participants", {})[participant_id] = {
        "participant_id": participant_id,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    write_json(INDEX_FILE, index)


def load_state(participant_id: str) -> dict:
    participant_id = safe_id(participant_id)
    remote = cloud_store.get("gemini_sessions", participant_id, "session")
    if remote:
        return {**blank_state(), **remote, "participant_id": participant_id}
    saved = read_json(record_path(participant_id), {})
    return {**blank_state(), **saved, "participant_id": participant_id}


def public_pretest_context(pretest: dict, limit: int = 3) -> dict:
    """対話中には正解を開示せず、提案手法と同程度の事前テスト情報を渡す。"""
    mistakes = []
    for item in pretest.get("mistakes", [])[:limit]:
        choices = item.get("choices", [])
        selected = int(item.get("selected") or 0)
        mistakes.append({
            "question_number": item.get("question_number"),
            "question": item.get("question", ""),
            "choices": choices,
            "selected": selected,
            "selected_text": (
                choices[selected - 1] if 1 <= selected <= len(choices) else "未回答"
            ),
        })
    return {
        "score": pretest.get("score", 0),
        "total": pretest.get("total", 20),
        "accuracy": pretest.get("accuracy", 0.0),
        "level": pretest.get("level", "不明"),
        "mistake_count": pretest.get("mistake_count", 0),
        "representative_mistakes": mistakes,
    }


def sanitize_turn(result: dict) -> dict:
    question = str(result.get("question", "")).strip()
    message = str(result.get("message", "")).strip()
    prohibited = ("問題を解いて", "解いてみて", "次の問題", "穴埋め", "選択肢から")
    if not question or any(text in question for text in prohibited):
        question = "これまでのTOEIC学習で困っていることを、具体的な場面とともに教えてください。"
    return {
        "message": message,
        "question": question,
    }


def generate_turn(data: dict) -> dict:
    turn_number = len(data["dialogue"]) + 1
    prompt = f"""あなたは一般的なGemini学習アシスタントです。
TOEIC Part 5を学ぶ利用者と自然に会話し、学習状況を把握した上で、最後に本人に合う学習提案を行います。

これは比較実験の通常Gemini条件です。特定の診断理論、固定された適性軸、学習者グラフ、
規則ベースの処遇選択は使用せず、事前テストと会話履歴から自由に判断してください。
一度に質問する内容は1つにし、既に回答された内容を聞き直さないでください。
対話中には問題、クイズ、穴埋め問題を提示せず、その場で解答を求めないでください。
練習問題は対話終了後のレポートだけで提示します。

事前テスト情報（正解は非開示）:
{json.dumps(public_pretest_context(data['pretest_result'] or {}), ensure_ascii=False)}

これまでの対話:
{json.dumps(data['dialogue'], ensure_ascii=False)}

現在は自由対話の質問{turn_number}回目です。
自由対話は{GEMINI_DIALOGUE_TURNS}回固定です。
終了判定は行わず、{GEMINI_DIALOGUE_TURNS}回目まで重複しない質問を1つずつ返してください。

JSONのみ返してください:
{{"message":"回答への短い応答","question":"次の質問"}}
"""
    result = gemini_json(prompt)
    if not isinstance(result, dict):
        raise RuntimeError("Geminiの応答がJSON形式ではありません。")
    return sanitize_turn(result)


def append_assistant_turn(data: dict, turn: dict) -> None:
    if turn["message"]:
        data["messages"].append({"role": "assistant", "content": turn["message"]})
    data["messages"].append({"role": "assistant", "content": turn["question"]})
    data["pending_question"] = turn["question"]


def finish_dialogue(data: dict) -> None:
    data["complete"] = True
    data["pending_question"] = None
    data["closing_pending"] = False
    data["messages"].append({
        "role": "assistant",
        "content": "ありがとうございます。\n\n対話が終了しました。学習提案を自動で作成します。",
    })
    save_state(data)
    generate_report(data)
    data["messages"].append({
        "role": "assistant",
        "content": "学習提案を作成しました。\n\n「学習提案」タブから、解説を順番に確認してください。",
    })
    save_state(data)


def start_closing(data: dict) -> None:
    """10ターン目として、回答不要の会話要約を表示する。"""
    prompt = f"""あなたは一般的なGemini学習アシスタントです。
次のTOEIC Part 5に関する会話を簡潔に振り返り、把握した学習状況をまとめてください。
特定の診断理論、固定された適性軸、学習者グラフ、ATI処遇規則は使用しないでください。
観測した発言と推測を混同せず、要約の各項目はMarkdownの箇条書きとして改行してください。
内容の相違点や補足を尋ねる質問は行わず、まとめだけを提示してください。
問題、クイズ、練習課題は提示しないでください。

会話履歴:
{json.dumps(data['dialogue'], ensure_ascii=False)}

JSONのみ返してください:
{{"message":"会話内容の簡潔な要約"}}
"""
    result = gemini_json(prompt)
    if not isinstance(result, dict):
        raise RuntimeError("GeminiのClosing応答がJSON形式ではありません。")
    message = str(result.get("message", "")).strip()
    if message:
        data["messages"].append({"role": "assistant", "content": message})
    data["messages"].append({
        "role": "assistant",
        "content": "対話のまとめが完了しました。\n\n学習提案を生成しています。",
    })
    data["pending_question"] = None
    data["closing_pending"] = False
    data["report_generation_pending"] = True
    save_state(data)


def accept_answer(data: dict, answer: str) -> None:
    question = str(data.get("pending_question") or "")
    data["messages"].append({"role": "user", "content": answer})
    phase = "Closing" if data.get("closing_pending") else "Dialogue"
    data["dialogue"].append({"question": question, "answer": answer, "phase": phase})
    data["pending_question"] = None
    if data.get("closing_pending"):
        finish_dialogue(data)
        return
    completed_dialogue_turns = sum(
        item.get("phase", "Dialogue") == "Dialogue" for item in data["dialogue"]
    )
    if completed_dialogue_turns >= GEMINI_DIALOGUE_TURNS:
        start_closing(data)
        return
    turn = generate_turn(data)
    append_assistant_turn(data, turn)
    save_state(data)


def generate_report(data: dict) -> str:
    pretest = data.get("pretest_result") or {}
    questions = load_practice_bank()
    candidates, weakness_tags = part5_candidates(questions, pretest)
    catalog = [
        {key: question[key] for key in (
            "id", "category", "question", "choices", "tags",
            "difficulty", "difficulty_label",
        )}
        for question in candidates
    ]
    prompt = f"""あなたは一般的なGemini学習アシスタントです。
事前テスト結果と通常の会話履歴を直接読み、本人がそのまま学習に使えるTOEIC Part 5教材を作ってください。
特定の診断理論、固定された適性軸、学習者グラフ、規則ベースの処遇選択は使用せず、通常のGeminiとして自由に判断してください。

事前テストは20問だけなので能力全般を断定しないでください。観測された正誤と本人の発言を区別してください。

【Markdown本文の構成】
## 1. 今回の学習目標
- 誤答傾向から優先分野を1～2個に絞り、学習後に何ができるようになるかを示す。

## 2. この分野の要点
- 教科書・参考書のように、用語、基本規則、文中での役割、見分ける根拠を説明する。
- 単なるおすすめや計画ではなく、実際に問題を解くために必要な内容を書く。

## 3. Part 5の解き方
- 対象分野の問題を解く標準的な手順を番号付きで示す。
- よくある誤りと、迷ったときの判断基準も示す。

## 4. 解説付き例題
- 優先分野ごとに例題を1問、合計1～2問だけ作る。
- 問題、選択肢、正解、解法手順、誤答選択肢が不適切な理由を直後に示す。
- これは理解用の例題であり、末尾の演習問題とは重複させない。

## 5. 学習の進め方
- 要点確認、例題、末尾の10問、誤答確認に取り組む順序を示す。固定の制限時間や所要時間は設定しない。

## 6. 学習後の確認
- 本人が確認できる到達基準を2～3個示す。
- まだ確認できていないことがあれば簡潔に記す。

本文は日本語で、見出し、短い段落、番号付き手順、表を適宜用い、約800～1200字を目安にしてください。
本文では上記の解説付き例題以外に、未解答の問題や課題を作成しないでください。
採点対象となる練習問題はプログラムが保存済み問題バンクから末尾に追加します。

事前テスト結果:
{json.dumps(pretest, ensure_ascii=False)}

会話履歴:
{json.dumps(data['dialogue'], ensure_ascii=False)}

事前テストから抽出した弱点タグ:
{json.dumps(weakness_tags, ensure_ascii=False)}

同じ保存済み問題バンクからPart 5を重複なしで10問選んでください:
{json.dumps(catalog, ensure_ascii=False)}

事前テストの範囲・難易度別結果を参照し、誤答傾向と既有知識に合う問題を選んでください。

JSONのみ返してください:
{{"report":"Markdown本文","selected_part5_ids":["問題IDを10件"],"practice_reason":"選択理由"}}
"""
    result = gemini_json(prompt)
    if not isinstance(result, dict) or not isinstance(result.get("report"), str):
        raise RuntimeError("Geminiのレポート形式が想定と異なります。")
    selected, _ = select_practice(
        result, questions, [question["id"] for question in candidates]
    )
    guided_explanations = generate_guided_explanations(result["report"], selected)
    practice = build_practice_section(
        selected,
        str(result.get("practice_reason", "")),
        guided_explanations,
    )
    data["selected_problem_ids"] = [question["id"] for question in selected]
    data["lesson_report"] = result["report"].rstrip()
    data["practice_reason"] = str(result.get("practice_reason", ""))
    data["practice_guided_explanations"] = guided_explanations
    data["report"] = result["report"].rstrip() + "\n\n" + practice
    data["material_page"] = "lesson"
    data["practice_answers"] = {}
    data["practice_score"] = 0
    data["practice_submitted"] = False
    save_state(data)
    return data["report"]


def start_new(data: dict) -> None:
    if data.get("dialogue") or data.get("report"):
        data.setdefault("past_diagnoses", []).append({
            "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "dialogue": data.get("dialogue", []),
            "report": data.get("report"),
        })
    participant_id = data.get("participant_id", "")
    pretest = enriched_pretest_result(participant_id)
    past = data.get("past_diagnoses", [])
    data.clear()
    data.update(blank_state())
    data["participant_id"] = participant_id
    data["pretest_result"] = pretest
    data["past_diagnoses"] = past
    save_state(data)


PORTAL_METHOD_LABEL = str(st.session_state.get("experiment_method_label", "B"))
st.set_page_config(page_title=f"手法{PORTAL_METHOD_LABEL}", page_icon="💬", layout="wide")
EXPERIMENT_MODE = bool(st.session_state.get("experiment_mode"))
PORTAL_PARTICIPANT_ID = str(st.session_state.get("experiment_participant_id", ""))
PORTAL_STAGE = str(st.session_state.get("experiment_stage", ""))
if EXPERIMENT_MODE:
    token = f"{PORTAL_PARTICIPANT_ID}:{PORTAL_STAGE}:gemini"
    if st.session_state.get("gemini_experiment_token") != token:
        st.session_state.gemini_baseline = load_state(PORTAL_PARTICIPANT_ID)
        if not st.session_state.gemini_baseline.get("pretest_result"):
            st.session_state.gemini_baseline["pretest_result"] = enriched_pretest_result(
                PORTAL_PARTICIPANT_ID
            )
        st.session_state.gemini_experiment_token = token
data = state()

st.title(f"💬 手法{PORTAL_METHOD_LABEL}")
st.caption(
    f"事前テストの結果を踏まえて、学習状況について対話します。"
    f"質問は{GEMINI_DIALOGUE_TURNS}回で、最後に回答不要のまとめを表示します。"
)

with st.sidebar:
    st.header("参加者")
    participant_input = st.text_input(
        "事前テストの参加者ID",
        value=PORTAL_PARTICIPANT_ID if EXPERIMENT_MODE else str(data.get("participant_id", "")),
        disabled=EXPERIMENT_MODE or bool(data.get("started")),
    )
    if not data.get("started"):
        participant_id = safe_id(participant_input)
        if participant_id != data.get("participant_id"):
            st.session_state.gemini_baseline = load_state(participant_id)
            data = st.session_state.gemini_baseline
        data["participant_id"] = participant_id
        latest = enriched_pretest_result(participant_id)
        if latest:
            stored = data.get("pretest_result") or {}
            if stored.get("reflection_answer"):
                latest["reflection_answer"] = stored["reflection_answer"]
            data["pretest_result"] = latest

    if data.get("pretest_result"):
        pretest = data["pretest_result"]
        st.success(f"事前テスト確認済み：{pretest['score']} / {pretest['total']}")
    else:
        st.warning("同じ参加者IDで事前テストを先に完了してください。")

    if not EXPERIMENT_MODE:
        if (learner_graph.GEMINI_API_KEY
                and learner_graph.GEMINI_API_KEY != "ここにGemini APIキーを入力"):
            st.success("APIキー設定済み")
        else:
            st.error("APIキーを設定してください。")

    if not EXPERIMENT_MODE and st.button("新しい対話を開始", use_container_width=True):
        start_new(data)
        st.rerun()

chat_tab, report_tab, history_tab = st.tabs(["対話", "学習提案", "記録"])

with chat_tab:
    for message in data["messages"]:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    if not data["started"]:
        start_requested = EXPERIMENT_MODE or st.button(
            "対話を開始", type="primary", use_container_width=True
        )
        if start_requested:
            if not data.get("pretest_result"):
                st.error("事前テスト結果が見つかりません。")
            else:
                try:
                    with st.spinner("対話を開始しています…"):
                        turn = generate_turn(data)
                    data["started"] = True
                    data["messages"].append({
                        "role": "assistant",
                        "content": "事前テスト結果を確認しました。学習状況について少しお話を聞かせてください。",
                    })
                    append_assistant_turn(data, turn)
                    save_state(data)
                    st.rerun()
                except Exception as exc:
                    st.error(f"対話を開始できませんでした: {exc}")
    elif data.get("report_generation_pending"):
        try:
            with st.spinner("学習提案を生成しています…"):
                generate_report(data)
            data["report_generation_pending"] = False
            data["complete"] = True
            data["messages"].append({
                "role": "assistant",
                "content": "学習提案を作成しました。\n\n「学習提案」タブから、解説を順番に確認してください。",
            })
            save_state(data)
            st.rerun()
        except Exception as exc:
            data["report_generation_pending"] = False
            data["complete"] = True
            save_state(data)
            st.error(f"学習提案を生成できませんでした: {exc}")
    elif not data["complete"] and data.get("pending_question"):
        if answer := st.chat_input("回答を入力してください"):
            try:
                spinner_text = (
                    "学習提案を生成しています…"
                    if data.get("closing_pending")
                    else "次の応答を考えています…"
                )
                with st.spinner(spinner_text):
                    accept_answer(data, answer.strip())
                st.rerun()
            except Exception as exc:
                st.error(f"応答を生成できませんでした: {exc}")
    elif not data["complete"]:
        st.warning("次の質問がありません。")
        if st.button("質問生成を再試行", type="primary", use_container_width=True):
            try:
                completed_dialogue_turns = sum(
                    item.get("phase", "Dialogue") == "Dialogue"
                    for item in data["dialogue"]
                )
                if completed_dialogue_turns >= GEMINI_DIALOGUE_TURNS:
                    start_closing(data)
                else:
                    turn = generate_turn(data)
                    append_assistant_turn(data, turn)
                save_state(data)
                st.rerun()
            except Exception as exc:
                st.error(f"質問を生成できませんでした: {exc}")
    else:
        st.success("対話は完了しています。学習提案タブへ進んでください。")

with report_tab:
    if not data["complete"]:
        st.info("先に対話を完了してください。")
    elif not data.get("report") and st.button(
        "学習提案を作成", type="primary", use_container_width=True
    ):
        try:
            with st.spinner("学習提案と練習問題を作成しています…"):
                generate_report(data)
            st.rerun()
        except Exception as exc:
            st.error(f"学習提案を作成できませんでした: {exc}")
    if data.get("report"):
        next_callback = None
        if EXPERIMENT_MODE:
            next_callback = lambda: experiment_flow.advance(
                PORTAL_PARTICIPANT_ID, PORTAL_STAGE
            )
        learning_material_ui.render_learning_material(
            data,
            save_state,
            f"gemini_{PORTAL_PARTICIPANT_ID}_{PORTAL_STAGE}",
            "gemini_learning_report.md",
            next_callback,
        )

with history_tab:
    past = data.get("past_diagnoses", [])
    if not past:
        st.info("過去の対話はありません。")
    for number, item in enumerate(reversed(past), 1):
        with st.expander(item.get("saved_at", f"過去の対話{number}")):
            for pair in item.get("dialogue", []):
                st.markdown(f"**システム:** {pair.get('question', '')}")
                st.write(pair.get("answer", ""))
            if item.get("report"):
                st.markdown(item["report"])
