"""Scordia Part 5問題401～500を候補にする事後テストα・β。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import streamlit as st

import cloud_store
import experiment_flow


BASE_DIR = Path(__file__).parent
RECORDS_DIR = BASE_DIR / "reading_diagnosis_records"
QUESTION_COUNT = 20
FORM_DESIGN_VERSION = "five-category-v1"
POSTTESTS = {
    "α": {
        "form": "alpha",
        "label": "α",
        "file": BASE_DIR / "question_data" / "scordia_posttest_pool_401_500.json",
    },
    "β": {
        "form": "beta",
        "label": "β",
        "file": BASE_DIR / "question_data" / "scordia_posttest_pool_401_500.json",
    },
}


def normalize_participant_id(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z_-]+", "-", value.strip()).strip("-")[:64]


def load_questions(config: dict) -> tuple[dict, list[dict]]:
    data = json.loads(config["file"].read_text(encoding="utf-8"))
    if data.get("question_count") != 100 or len(data.get("questions", [])) != 100:
        raise ValueError("Scordia Part 5の401～500問を読み込めません。")
    ids = data.get("forms", {}).get(config["form"], [])
    by_id = {question["id"]: question for question in data.get("questions", [])}
    questions = [by_id[question_id] for question_id in ids if question_id in by_id]
    if len(questions) != QUESTION_COUNT:
        raise ValueError(f"事後テスト用Part 5を{QUESTION_COUNT}問読み込めません。")
    return data, questions


def existing_record(participant_id: str, form: str) -> Path | dict | None:
    if cloud_store.is_configured():
        for row in cloud_store.list_records(
            "test_results", participant_id, f"posttest_{form.lower()}_"
        ):
            record = row.get("payload", {})
            if (
                record.get("source_question_range") == "401-500"
                and record.get("form_design", {}).get("version")
                == FORM_DESIGN_VERSION
            ):
                return record
        return None
    directory = RECORDS_DIR / participant_id
    files = sorted(directory.glob(f"posttest_{form.lower()}_*.json"), reverse=True)
    for path in files:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if (
            record.get("source_question_range") == "401-500"
            and record.get("form_design", {}).get("version")
            == FORM_DESIGN_VERSION
        ):
            return path
    return None


def score_test(questions: list[dict], answers: dict[int, int]) -> dict:
    responses = []
    for display_number, question in enumerate(questions, 1):
        selected = answers[question["number"]]
        responses.append({
            "question_number": display_number,
            "source_question_number": question["number"],
            "selected": selected,
            "answer": question["answer"],
            "correct": selected == question["answer"],
            "category": question.get("category", ""),
            "test_category": question.get("test_category", "未分類"),
            "difficulty_label": question.get("difficulty_label", ""),
            "tags": question.get("tags", []),
        })
    score = sum(item["correct"] for item in responses)

    def summarize(key: str) -> dict:
        values = {}
        for response in responses:
            labels = response.get(key, []) if key == "tags" else [response.get(key, "不明")]
            for label in labels:
                if label in {"文法", "語彙"} and key == "tags":
                    continue
                item = values.setdefault(str(label), {"correct": 0, "total": 0})
                item["total"] += 1
                item["correct"] += int(response["correct"])
        return values

    return {
        "score": score,
        "total": len(responses),
        "accuracy": score / len(responses),
        "responses": responses,
        "diagnostic_breakdown": {
            "category": summarize("test_category"),
            "broad_category": summarize("category"),
            "difficulty": summarize("difficulty_label"),
            "tags": summarize("tags"),
        },
    }


def save_result(participant_id: str, config: dict, source_urls: list[str],
                form_design: dict, result: dict, elapsed_seconds: int) -> Path:
    directory = RECORDS_DIR / participant_id
    directory.mkdir(parents=True, exist_ok=True)
    completed_at = datetime.now().astimezone()
    form = config["form"]
    path = directory / f"posttest_{form.lower()}_{completed_at.strftime('%Y%m%d_%H%M%S_%f')}.json"
    payload = {
        "participant_id": participant_id,
        "test_type": "learning_posttest",
        "form": form,
        "section": "TOEIC Part 5",
        "question_count": QUESTION_COUNT,
        "source_urls": source_urls,
        "source_question_range": "401-500",
        "form_design": form_design,
        "permission_note": "研究実験での利用許可を取得済み",
        "completed_at": completed_at.isoformat(timespec="seconds"),
        "elapsed_seconds": elapsed_seconds,
        **result,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    cloud_store.upsert("test_results", participant_id, path.name, payload)
    return path


st.set_page_config(page_title="実験後 TOEIC Part 5テスト", page_icon="📝", layout="centered")
st.title("📝 実験後 TOEIC Part 5テスト")
st.caption(
    "Scordia Part 5の401～500問を候補とし、"
    "事前テストと同じ5カテゴリー・難易度構成で20問出題します。"
)

EXPERIMENT_MODE = bool(st.session_state.get("experiment_mode"))
PORTAL_PARTICIPANT_ID = str(st.session_state.get("experiment_participant_id", ""))
PORTAL_STAGE = str(st.session_state.get("experiment_stage", ""))
PORTAL_FORM = str(st.session_state.get("experiment_posttest_form", "alpha"))
form_labels = list(POSTTESTS)
portal_label = next(
    (label for label, item in POSTTESTS.items() if item["form"] == PORTAL_FORM),
    form_labels[0],
)
selected_label = st.selectbox(
    "事後テストのフォーム",
    form_labels,
    index=form_labels.index(portal_label),
    disabled=EXPERIMENT_MODE,
)
config = POSTTESTS[selected_label]
participant_id = normalize_participant_id(
    st.text_input(
        "参加者ID",
        value=PORTAL_PARTICIPANT_ID,
        help="事前テストおよび診断で使用した参加者IDと同じ値を入力してください。",
        disabled=EXPERIMENT_MODE,
    )
)

if not participant_id:
    st.info("参加者IDを入力してください。")
    st.stop()

try:
    data, questions = load_questions(config)
except (OSError, json.JSONDecodeError, ValueError) as exc:
    st.error(f"問題データを読み込めませんでした: {exc}")
    st.stop()

st.markdown(
    "出典：[Scordia Part 5練習問題](https://scordia.net/listening)"
)
st.info(
    f"フォーム{config['label']}はPart 5・{QUESTION_COUNT}問です。"
    "実験条件を保つため、終了直後には正解・解説を表示しません。"
)

saved = existing_record(participant_id, config["form"])
if saved:
    record = saved if isinstance(saved, dict) else json.loads(saved.read_text(encoding="utf-8"))
    st.success(
        f"参加者ID `{participant_id}` はフォーム{config['label']}を受験済みです。"
    )
    st.info(f"お疲れさまでした。事後テスト{config['label']}は終了です。")
    st.write(f"保存済み得点：{record.get('score', 0)} / {record.get('total', QUESTION_COUNT)}")
    st.write("同一フォームの重複受験を防ぐため、再受験できません。")
    if EXPERIMENT_MODE and st.button("次のステップへ", type="primary", use_container_width=True):
        experiment_flow.advance(participant_id, PORTAL_STAGE)
        st.rerun()
    st.stop()

session_key = f"posttest_started_{participant_id}_{config['form']}"
if session_key not in st.session_state:
    st.session_state[session_key] = datetime.now()

with st.form(f"posttest_{participant_id}_{config['form']}"):
    answers: dict[int, int | None] = {}
    st.header(f"事後テスト{config['label']}：TOEIC Part 5")
    for index, question in enumerate(questions, 1):
        st.markdown(f"**問{index}. {question['question']}**")
        options = list(range(1, len(question["choices"]) + 1))
        answers[question["number"]] = st.radio(
            f"問{index}の選択肢",
            options,
            index=None,
            format_func=lambda value, choices=question["choices"]: (
                f"({chr(64 + value)}) {choices[value - 1]}"
            ),
            key=f"post_{config['form']}_{participant_id}_{question['number']}",
            label_visibility="collapsed",
        )
    submitted = st.form_submit_button("回答を提出", type="primary", use_container_width=True)

if submitted:
    unanswered = [
        index for index, question in enumerate(questions, 1)
        if answers.get(question["number"]) is None
    ]
    if unanswered:
        st.error(f"未回答の問題があります：{', '.join(map(str, unanswered))}")
    else:
        elapsed = int((datetime.now() - st.session_state[session_key]).total_seconds())
        result = score_test(questions, {number: int(answer) for number, answer in answers.items()})
        source_urls = [item["source_url"] for item in data.get("sets", [])]
        path = save_result(
            participant_id, config, source_urls, data.get("form_design", {}), result, elapsed
        )
        st.success(f"事後テスト{config['label']}を保存しました。")
        st.info(f"お疲れさまでした。事後テスト{config['label']}は終了です。")
        st.write(f"得点：{result['score']} / {result['total']}")
        minutes, seconds = divmod(elapsed, 60)
        st.write(f"所要時間：{minutes}分{seconds}秒")
        st.subheader("範囲・難易度別の結果")
        for group_label, group_key in (("分野", "category"), ("難易度", "difficulty")):
            st.markdown(f"**{group_label}**")
            for label, values in result["diagnostic_breakdown"][group_key].items():
                rate = values["correct"] / values["total"]
                st.write(f"{label}：{values['correct']} / {values['total']}（{rate:.0%}）")
        st.caption(f"保存先：{path}")
        st.caption("正解と解説は実験終了後に確認してください。")
        if EXPERIMENT_MODE and st.button("次のステップへ", type="primary", use_container_width=True):
            experiment_flow.advance(participant_id, PORTAL_STAGE)
            st.rerun()
