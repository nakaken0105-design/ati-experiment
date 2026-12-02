"""事前テスト結果をATI診断と最終レポートへ連携する共通処理。"""

from __future__ import annotations

import re
from pathlib import Path

import cloud_store
from learner_graph import BASE_DIR, read_json

RECORDS_DIR = BASE_DIR / "reading_diagnosis_records"
QUESTION_FILE = BASE_DIR / "question_data" / "scordia_pretest_pool_301_400.json"
FORM_DESIGN_VERSION = "five-category-v1"


def normalize_participant_id(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z_-]+", "-", value.strip()).strip("-")[:64]


def latest_pretest_record(participant_id: str) -> tuple[dict | None, Path | None]:
    participant_id = normalize_participant_id(participant_id)
    if not participant_id:
        return None, None
    if cloud_store.is_configured():
        for row in cloud_store.list_records("test_results", participant_id, "pretest_"):
            record = row.get("payload", {})
            if (record.get("test_type") == "prior_knowledge_pretest"
                    and record.get("source_question_range") == "301-400"
                    and record.get("form_design", {}).get("version")
                    == FORM_DESIGN_VERSION):
                return record, Path(f"supabase/{row.get('record_key', 'pretest')}")
        return None, None
    files = sorted((RECORDS_DIR / participant_id).glob("pretest_*.json"), reverse=True)
    for path in files:
        record = read_json(path, {})
        if (record.get("test_type") == "prior_knowledge_pretest"
                and record.get("source_question_range") == "301-400"
                and record.get("form_design", {}).get("version")
                == FORM_DESIGN_VERSION):
            return record, path
    return None, None


def enriched_pretest_result(participant_id: str) -> dict | None:
    """得点に加え、誤答問題の本文・選択肢・正解をレポート用に返す。"""
    record, path = latest_pretest_record(participant_id)
    if not record:
        return None
    bank = read_json(QUESTION_FILE, {})
    by_number = {
        int(question["number"]): question
        for question in bank.get("questions", [])
        if question.get("part") == "Part 5"
    }
    mistakes = []
    for response in record.get("responses", []):
        if response.get("correct"):
            continue
        display_number = int(response.get("question_number", 0))
        source_number = int(response.get("source_question_number", display_number))
        question = by_number.get(source_number, {})
        mistakes.append({
            "question_number": display_number,
            "source_question_number": source_number,
            "question": question.get("question", ""),
            "choices": question.get("choices", []),
            "selected": response.get("selected"),
            "answer": response.get("answer"),
            "explanation": question.get("explanation", ""),
            "category": question.get("category", ""),
            "test_category": question.get("test_category", ""),
            "difficulty": question.get("difficulty"),
            "difficulty_label": question.get("difficulty_label", ""),
            "tags": question.get("tags", []),
        })
    return {
        "participant_id": record.get("participant_id", participant_id),
        "completed_at": record.get("completed_at", ""),
        "score": record.get("score", 0),
        "total": record.get("total", 20),
        "accuracy": record.get("accuracy", 0.0),
        "level": record.get("level", "不明"),
        "elapsed_seconds": record.get("elapsed_seconds", 0),
        "diagnostic_breakdown": record.get("diagnostic_breakdown", {}),
        "mistake_count": len(mistakes),
        "mistakes": mistakes,
        "source_record": str(path) if path else "",
    }


def pretest_reflection_question(pretest: dict, limit: int = 3) -> str | None:
    """正解を開示せず、代表的な誤答について選択理由を尋ねる。"""
    mistakes = pretest.get("mistakes", [])[:limit]
    if not mistakes:
        return None
    lines = ["事前テストで間違えた代表問題について、なぜその選択肢を選んだか教えてください。"]
    for mistake in mistakes:
        choices = mistake.get("choices", [])
        selected = int(mistake.get("selected") or 0)
        selected_text = choices[selected - 1] if 1 <= selected <= len(choices) else "未回答"
        question = str(mistake.get("question", ""))
        lines.append(
            f"問{mistake.get('question_number')}：{question} "
            f"／選択：{chr(64 + selected) if selected else '-'} {selected_text}"
        )
    lines.append("知識不足、文構造の読み違い、語彙、迷った点、時間不足など、覚えている範囲で構いません。")
    return "\n".join(lines)
