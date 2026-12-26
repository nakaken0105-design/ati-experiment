"""許諾済みScordia Part 5問題301～400を候補にする事前診断アプリ。"""

import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

import streamlit as st

import cloud_store
import experiment_flow


DATA_FILE = Path(__file__).with_name("question_data") / "scordia_pretest_pool_301_400.json"
RECORDS_DIR = Path(__file__).with_name("reading_diagnosis_records")
PART5_QUESTION_COUNT = 20
FORM_DESIGN_VERSION = "five-category-v1"


def load_data():
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    if data.get("question_count") != 100 or len(data.get("questions", [])) != 100:
        raise ValueError("Scordia Part 5の301～400問を読み込めませんでした。")
    return data


def form_questions(data):
    ids = data.get("forms", {}).get("pretest", [])
    by_id = {question["id"]: question for question in data.get("questions", [])}
    questions = [by_id[question_id] for question_id in ids if question_id in by_id]
    if len(questions) != PART5_QUESTION_COUNT:
        raise ValueError(f"事前テスト用Part 5を{PART5_QUESTION_COUNT}問読み込めませんでした。")
    return questions


def normalize_participant_id(value):
    return re.sub(r"[^0-9A-Za-z_-]+", "-", value.strip()).strip("-")[:64]


def participant_records(participant_id):
    if cloud_store.is_configured():
        return [
            row["payload"] for row in cloud_store.list_records(
                "test_results", participant_id, "pretest_"
            )
            if (
                row.get("payload", {}).get("source_question_range") == "301-400"
                and row.get("payload", {}).get("form_design", {}).get("version")
                == FORM_DESIGN_VERSION
            )
        ]
    records = []
    for path in sorted((RECORDS_DIR / participant_id).glob("pretest_*.json"), reverse=True):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if (
            record.get("source_question_range") == "301-400"
            and record.get("form_design", {}).get("version") == FORM_DESIGN_VERSION
        ):
            records.append(record)
    return records


def save_result(participant_id, result, source_urls, form_design):
    directory = RECORDS_DIR / participant_id
    directory.mkdir(parents=True, exist_ok=True)
    completed_at = datetime.now().astimezone()
    output_file = directory / f"pretest_{completed_at.strftime('%Y%m%d_%H%M%S_%f')}.json"
    payload = {
        "participant_id": participant_id,
        "test_type": "prior_knowledge_pretest",
        "section": "TOEIC Part 5",
        "question_count": PART5_QUESTION_COUNT,
        "source_urls": source_urls,
        "source_question_range": "301-400",
        "form_design": form_design,
        "permission_note": "研究実験での利用許可を取得済み",
        "completed_at": completed_at.isoformat(timespec="seconds"),
        "elapsed_seconds": result["elapsed_seconds"],
        "score": result["score"],
        "total": result["total"],
        "accuracy": result["rate"],
        "level": result["level"],
        "diagnostic_breakdown": result["diagnostic_breakdown"],
        "responses": [
            {
                "question_number": index,
                "source_question_number": row["number"],
                "selected": row["selected"],
                "answer": row["answer"],
                "correct": row["correct"],
                "test_category": row.get("test_category", "未分類"),
                "broad_category": row.get("category", ""),
                "difficulty_label": row.get("difficulty_label", ""),
                "tags": row.get("tags", []),
            }
            for index, row in enumerate(result["rows"], 1)
        ],
    }
    output_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    cloud_store.upsert("test_results", participant_id, output_file.name, payload)
    return output_file


def score_test(questions, answers, elapsed_seconds):
    rows = []
    for display_number, question in enumerate(questions, 1):
        selected = answers[question["number"]]
        rows.append({
            **question,
            "selected": selected,
            "correct": selected == question["answer"],
        })
    score = sum(row["correct"] for row in rows)
    rate = score / len(rows)
    if rate < 0.50:
        level = "基礎"
        guidance = "Part 5の文法・語彙を固めてから、Part 6・7の短い文書へ進む段階です。"
    elif rate < 0.75:
        level = "標準"
        guidance = "基礎は身についています。正答率が低いPartを優先して復習してください。"
    else:
        level = "応用"
        guidance = "正確さは安定しています。誤答分析と時間配分の改善へ進めます。"

    part_results = {}
    parts = list(dict.fromkeys(row["part"] for row in rows))
    for part in parts:
        part_rows = [row for row in rows if row["part"] == part]
        part_results[part] = {
            "correct": sum(row["correct"] for row in part_rows),
            "total": len(part_rows),
        }
    weakest_part = min(
        part_results,
        key=lambda part: part_results[part]["correct"] / part_results[part]["total"],
    )

    def summarize(key):
        values = {}
        for row in rows:
            labels = row.get(key, []) if key == "tags" else [row.get(key, "不明")]
            for label in labels:
                if label in {"文法", "語彙"} and key == "tags":
                    continue
                item = values.setdefault(str(label), {"correct": 0, "total": 0})
                item["total"] += 1
                item["correct"] += int(row["correct"])
        return values

    return {
        "score": score,
        "total": len(rows),
        "rate": rate,
        "level": level,
        "guidance": guidance,
        "part_results": part_results,
        "weakest_part": weakest_part,
        "elapsed_seconds": elapsed_seconds,
        "rows": rows,
        "diagnostic_breakdown": {
            "category": summarize("test_category"),
            "broad_category": summarize("category"),
            "difficulty": summarize("difficulty_label"),
            "tags": summarize("tags"),
        },
    }


def result_csv(result):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["question_number", "part", "selected", "answer", "correct"])
    for index, row in enumerate(result["rows"], 1):
        writer.writerow([
            index, row["part"], row["selected"], row["answer"],
            int(row["correct"]),
        ])
    return output.getvalue()


EXPERIMENT_MODE = bool(st.session_state.get("experiment_mode"))
STANDALONE_PRETEST_MODE = bool(st.session_state.get("standalone_pretest_mode"))
PORTAL_PARTICIPANT_ID = str(st.session_state.get("experiment_participant_id", ""))

st.set_page_config(page_title="実験前 既有知識テスト", page_icon="📖", layout="centered")
st.title("📖 実験前 既有知識テスト")
if STANDALONE_PRETEST_MODE:
    st.caption("TOEIC Part 5形式の問題20問に回答してください。")
else:
    st.caption(
        "Scordia Part 5の301～400問を候補とし、"
        "5カテゴリーと難易度を統制した20問を使用します。"
    )
    st.markdown(
        "出典：[Scordia Part 5練習問題](https://scordia.net/listening)"
    )
st.info(
    "このテストは実験開始前の既有知識を測定するものです。"
    "結果は研究用の指標であり、公式TOEICスコアではありません。"
)

try:
    data = load_data()
    questions = form_questions(data)
except (OSError, json.JSONDecodeError, ValueError) as exc:
    st.error(f"問題データを読み込めませんでした: {exc}")
    st.stop()

participant_id = normalize_participant_id(
    st.text_input(
        "参加者ID",
        value=PORTAL_PARTICIPANT_ID,
        placeholder="例：P001",
        help="氏名やメールアドレスではなく、研究用に割り当てられたIDを入力してください。",
        disabled=EXPERIMENT_MODE,
    )
)
if not participant_id:
    st.info("参加者IDを入力するとテストを開始できます。")
    st.stop()

existing_records = participant_records(participant_id)
if existing_records and (
    STANDALONE_PRETEST_MODE
    or st.session_state.get("scordia_result_participant") != participant_id
):
    latest = existing_records[0]
    st.success(f"参加者ID `{participant_id}` の事前テストは完了しています。")
    st.info("お疲れさまでした。事前テストは終了です。")
    if not STANDALONE_PRETEST_MODE:
        st.write(f"得点：{latest.get('score', 0)} / {latest.get('total', PART5_QUESTION_COUNT)}")
    st.write("重複受験を防ぐため、このIDでは再受験できません。")
    if EXPERIMENT_MODE and st.button("次のステップへ", type="primary", use_container_width=True):
        experiment_flow.advance(participant_id, "pretest")
        st.rerun()
    st.stop()

if st.session_state.get("scordia_active_participant") != participant_id:
    st.session_state.scordia_active_participant = participant_id
    st.session_state.scordia_started_at = datetime.now()
    st.session_state.scordia_result = None

if "scordia_started_at" not in st.session_state:
    st.session_state.scordia_started_at = datetime.now()
if "scordia_result" not in st.session_state:
    st.session_state.scordia_result = None

with st.form("scordia_reading_test"):
    answers = {}
    previous_context = None
    previous_part = None
    for display_number, question in enumerate(questions, 1):
        if question["part"] != previous_part:
            st.header(question["part"])
            previous_part = question["part"]
            previous_context = None
        if question["passage"] and question["context_id"] != previous_context:
            st.markdown("#### 文書")
            st.markdown(question["passage"].replace("\n", "  \n"))
            previous_context = question["context_id"]

        st.markdown(f"### 第{display_number}問")
        st.write(question["question"])
        labels = [
            f"{chr(65 + index)}. {choice}"
            for index, choice in enumerate(question["choices"])
        ]
        selected = st.radio(
            f"第{display_number}問の解答",
            labels,
            index=None,
            key=f"scordia_answer_{question['number']}",
            label_visibility="collapsed",
        )
        answers[question["number"]] = labels.index(selected) + 1 if selected else None
        st.divider()

    submitted = st.form_submit_button("採点・診断する", type="primary", use_container_width=True)

if submitted:
    unanswered = [
        index for index, question in enumerate(questions, 1)
        if answers.get(question["number"]) is None
    ]
    if unanswered:
        st.session_state.scordia_result = None
        st.error(
            f"未回答が{len(unanswered)}問あります："
            + ", ".join(str(number) for number in unanswered[:15])
            + ("…" if len(unanswered) > 15 else "")
        )
    else:
        elapsed = int((datetime.now() - st.session_state.scordia_started_at).total_seconds())
        result_to_save = score_test(
            questions,
            {number: int(answer) for number, answer in answers.items()},
            elapsed,
        )
        source_urls = [item["source_url"] for item in data.get("sets", [])]
        saved_file = save_result(
            participant_id, result_to_save, source_urls, data.get("form_design", {})
        )
        result_to_save["saved_file"] = str(saved_file)
        st.session_state.scordia_result = result_to_save
        st.session_state.scordia_result_participant = participant_id
        if STANDALONE_PRETEST_MODE:
            st.rerun()

result = st.session_state.scordia_result
if result:
    if STANDALONE_PRETEST_MODE:
        st.header("事前テスト完了")
        st.success(
            "お疲れさまでした。事前テストは終了です。"
            "回答は研究用データとして保存しました。この画面を閉じてください。"
        )
    else:
        st.header("診断結果")
        st.info("お疲れさまでした。事前テストは終了です。")
        col1, col2, col3 = st.columns(3)
        col1.metric("正答数", f"{result['score']} / {result['total']}")
        col2.metric("正答率", f"{result['rate']:.0%}")
        col3.metric("到達度の目安", result["level"])
        minutes, seconds = divmod(result["elapsed_seconds"], 60)
        st.write(f"所要時間：{minutes}分{seconds}秒")
        st.write(result["guidance"])

        st.subheader("Part 5の結果")
        for part, values in result["part_results"].items():
            rate = values["correct"] / values["total"]
            st.progress(rate, text=f"{part}: {values['correct']} / {values['total']}（{rate:.0%}）")
        st.subheader("範囲・難易度別の結果")
        for group_label, group_key in (("分野", "category"), ("難易度", "difficulty")):
            st.markdown(f"**{group_label}**")
            for label, values in result["diagnostic_breakdown"][group_key].items():
                rate = values["correct"] / values["total"]
                st.write(f"{label}：{values['correct']} / {values['total']}（{rate:.0%}）")
        st.caption("正解・解説は後続の学習へ影響しないよう、実験終了まで表示しません。")
        st.success("回答、採点結果、所要時間を参加者ID別に保存しました。")

        st.download_button(
            "診断結果をCSVで保存",
            result_csv(result),
            "scordia_reading_diagnosis_result.csv",
            "text/csv",
        )
    if EXPERIMENT_MODE and st.button("次のステップへ", type="primary", use_container_width=True):
        experiment_flow.advance(participant_id, "pretest")
        st.rerun()

