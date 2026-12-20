"""手法A：適性―処遇対応に基づくTOEIC学習方略対話アプリ。

事前・事後テストや問題演習は行わず、対話で得た情報から一定期間の
学習方略を提案する。Closingの方針案に対する参加者の意見を受け取った後、
その内容を反映した詳細な学習提案を生成する。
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
from report import generate_closing_summary, generate_learning_strategy_report


APP_TITLE = "TOEIC学習方略支援（手法A）"
METHOD_LABEL = "A"
QUESTION_COUNT = 15
OPENING_QUESTIONS = 4
RECORD_NAMESPACE = "method_a_sessions"
RECORD_KEY = "latest"
LOCAL_RECORD_DIR = Path(__file__).resolve().parent / "method_a_records"

AXIS_LEVELS = {
    "PRIOR_KNOWLEDGE": ["初学", "基礎", "中級", "熟達"],
    "MOTIVATION": ["低", "揺れ", "中", "高"],
    "DIALOGUE_AGENCY": ["受動的", "混合", "能動的"],
    "CONSTRAINTS": ["制約なし", "制約あり", "強い制約"],
}
APTITUDE_AXES = ("PRIOR_KNOWLEDGE", "MOTIVATION", "DIALOGUE_AGENCY")

DEFAULT_LEVELS = {
    "PRIOR_KNOWLEDGE": "基礎",
    "MOTIVATION": "中",
    "DIALOGUE_AGENCY": "混合",
    "CONSTRAINTS": "制約あり",
}

# Shute & Zapata-Rivera (2012) の適応可能な教授変数を基礎に、
# フィードバック、内容順序、足場かけ、提示方法を処遇として操作化する。
# 既有知識との対応は専門性逆転効果（Kalyuga, 2007）を根拠に、
# 初学者ほど明示的な支援を厚くし、熟達者ほど支援を縮小する。
TREATMENT_CATALOG = {
    # フィードバック
    "DETAILED_FEEDBACK": {
        "dimension": "フィードバック",
        "description": "理由、具体例、実行手順を省略せずに説明する",
    },
    "GUIDED_FEEDBACK": {
        "dimension": "フィードバック",
        "description": "要点と手がかりを示し、自己確認を促してから補足する",
    },
    "CONCISE_FEEDBACK": {
        "dimension": "フィードバック",
        "description": "既知の基礎説明を短縮し、判断理由と自己説明を重視する",
    },
    # 内容・順序
    "FOUNDATION_FIRST_SEQUENCE": {
        "dimension": "内容・順序",
        "description": "前提となる基礎から固定した順序で取り組ませる",
    },
    "WEAKNESS_PRIORITY_SEQUENCE": {
        "dimension": "内容・順序",
        "description": "確認できた弱点と目標への寄与が大きい内容を優先する",
    },
    "LEARNER_CONTROLLED_SEQUENCE": {
        "dimension": "内容・順序",
        "description": "候補と根拠を示し、本人が重点と順序を選べるようにする",
    },
    # スキャフォールディング
    "HIGH_SCAFFOLDING": {
        "dimension": "スキャフォールディング",
        "description": "見本、細かな手順、確認基準を明示して強く支える",
    },
    "GUIDED_SCAFFOLDING": {
        "dimension": "スキャフォールディング",
        "description": "部分的な手順と問いかけを示し、自力で決める範囲を残す",
    },
    "FADED_SCAFFOLDING": {
        "dimension": "スキャフォールディング",
        "description": "不要な手がかりを減らし、自己判断と自己説明へ責任を移す",
    },
    # 教材・方略の提示方法
    "STEPWISE_PRESENTATION": {
        "dimension": "提示方法",
        "description": "全体像を短く示した後、実行内容を段階ごとに提示する",
    },
    "OVERVIEW_CHOICE_PRESENTATION": {
        "dimension": "提示方法",
        "description": "全体像、選択肢、判断基準を中心に簡潔に提示する",
    },
    # 動機づけ、対話主導性、実行可能性に対応する補助的処遇
    "RAPPORT_SUPPORT": {
        "dimension": "動機づけ支援",
        "description": "不安や負担感を受け止め、実行可能感を損なわない",
    },
    "EVOKE_CHANGE_TALK": {
        "dimension": "動機づけ支援",
        "description": "学習する本人の理由、希望、できそうな点を引き出す",
    },
    "COLLABORATIVE_PLANNING": {
        "dimension": "動機づけ支援",
        "description": "本人が選べる具体的な行動計画を共同で作る",
    },
    "SYSTEM_GUIDED_PLANNING": {
        "dimension": "対話主導性",
        "description": "判断負担を抑え、システムが具体案を示して本人の承認を得る",
    },
    "SHARED_CONTROL_PLANNING": {
        "dimension": "対話主導性",
        "description": "複数案を示し、システムと本人が分担して計画を決める",
    },
    "LEARNER_LED_PLANNING": {
        "dimension": "対話主導性",
        "description": "本人の提案と選択を中心にし、必要な場合だけ補足する",
    },
    "CONSTRAINT_ADAPTATION": {
        "dimension": "実行可能性",
        "description": "時間、頻度、教材などの制約内で実行可能にする",
    },
}

# 推定確認は教授上の処遇ではなく、誤推定を防ぐ診断上の安全処理として分ける。
DIAGNOSTIC_ACTIONS = {
    "VERIFY_INFERENCE": "確信の低い推定は断定せず、追加の回答で確かめる",
}

TREATMENT_DESCRIPTIONS = {
    code: f"{item['dimension']}：{item['description']}"
    for code, item in TREATMENT_CATALOG.items()
}
TREATMENT_DESCRIPTIONS.update(DIAGNOSTIC_ACTIONS)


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
        # ローカル保存は完了しているため、対話自体は継続できるようにする。
        st.warning(f"クラウドへの記録保存に失敗しました。ローカルには保存済みです: {exc}")


def migrate_record(record: dict[str, Any]) -> dict[str, Any]:
    """旧形式の方略データをreport.py形式へ読み替える。"""
    version = int(record.get("schema_version", 1))
    if version < 2:
        for key in ("initial_strategy", "final_strategy"):
            old = record.get(key)
            if not isinstance(old, dict) or "report" in old:
                continue
            data = old.get("data", {}) if isinstance(old.get("data"), dict) else {}
            summary = string_list(data.get("closing_summary"), limit=5)
            markdown = str(old.get("markdown", "")).strip()
            if markdown:
                record[key] = {"closing_summary": summary, "report": markdown}
    if record.get("status") == "dialogue":
        record["question_limit"] = QUESTION_COUNT
    record.setdefault("closing_summary", [])
    record.setdefault("closing_feedback", "")
    record.setdefault("clarifications", [])
    record["schema_version"] = 5
    return record


def load_record(participant_id: str) -> dict[str, Any] | None:
    try:
        cloud = cloud_store.get(RECORD_NAMESPACE, participant_id, RECORD_KEY)
        if isinstance(cloud, dict):
            return migrate_record(cloud)
    except Exception as exc:
        st.warning(f"クラウドの記録を読み込めませんでした。ローカル記録を確認します: {exc}")

    path = local_record_path(participant_id)
    if not path.exists():
        return None
    try:
        with path.open(encoding="utf-8") as file:
            value = json.load(file)
        return migrate_record(value) if isinstance(value, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def initial_state() -> dict[str, Any]:
    return {
        "profile": {
            "current_score": "不明",
            "target_score": "不明",
            "deadline": "不明",
            "available_time": "不明",
            "weak_areas": [],
            "strengths": [],
            "current_methods": [],
            "general_learning_methods": [],
            "vocabulary_grammar_methods": [],
            "error_handling": [],
            "review_habits": [],
            "understanding_checks": [],
            "learning_difficulties": [],
            "available_resources": [],
            "preferences": [],
            "constraints": [],
        },
        "axes": {
            axis: {
                "level": DEFAULT_LEVELS[axis],
                "confidence": 0.0,
                "evidence": [],
            }
            for axis in AXIS_LEVELS
        },
        "missing_information": [
            "現在のTOEIC水準",
            "目標スコア",
            "達成期限",
            "利用可能な学習時間",
            "得意・苦手な技能",
            "語彙・文法の普段の学習方法",
            "英語以外を含む普段の学習方法",
            "誤答したときの対応",
            "復習の頻度と方法",
            "理解度の確認方法",
            "普段の学習上の困りごと",
        ],
    }


def question_message(acknowledgement: str, question: str) -> str:
    return "\n\n".join(part for part in (acknowledgement, question) if part)


def new_record(participant_id: str) -> dict[str, Any]:
    state = initial_state()
    treatments = select_treatments(state)
    generated = next_question(
        dialogue=[],
        state=state,
        treatments=treatments,
        next_number=1,
    )
    first_question = generated["question"]
    first_message = question_message(generated["acknowledgement"], first_question)
    started_at = now_iso()
    return {
        "schema_version": 5,
        "participant_id": participant_id,
        "method_label": METHOD_LABEL,
        "status": "dialogue",
        "question_limit": QUESTION_COUNT,
        "answered_questions": 0,
        "current_question": first_question,
        "current_target_axis": generated["target_axis"],
        "messages": [{"role": "assistant", "content": first_message, "kind": "question"}],
        "dialogue": [],
        "clarifications": [],
        "state_history": [],
        "latest_state": state,
        "selected_treatments": treatments,
        "closing_summary": [],
        "closing_feedback": "",
        "initial_strategy": None,
        "strategy_feedback": "",
        "final_strategy": None,
        "started_at": started_at,
        "updated_at": started_at,
        "completed_at": None,
    }


def compact_dialogue(dialogue: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {
            "phase": str(item.get("phase", "")),
            "question": str(item.get("question", "")),
            "answer": str(item.get("answer", "")),
        }
        for item in dialogue
    ]


def clamp_confidence(value: Any) -> float:
    try:
        return round(max(0.0, min(1.0, float(value))), 2)
    except (TypeError, ValueError):
        return 0.0


def string_list(value: Any, limit: int = 8) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()][:limit]


def normalize_state(raw: Any, previous: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return previous

    previous_profile = previous.get("profile", {})
    raw_profile = raw.get("profile", {}) if isinstance(raw.get("profile"), dict) else {}
    profile: dict[str, Any] = {}
    scalar_profile_keys = ("current_score", "target_score", "deadline", "available_time")
    list_profile_keys = (
        "weak_areas",
        "strengths",
        "current_methods",
        "general_learning_methods",
        "vocabulary_grammar_methods",
        "error_handling",
        "review_habits",
        "understanding_checks",
        "learning_difficulties",
        "available_resources",
        "preferences",
        "constraints",
    )
    for key in scalar_profile_keys:
        candidate = str(raw_profile.get(key, "")).strip()
        profile[key] = candidate or str(previous_profile.get(key, "不明"))
    for key in list_profile_keys:
        candidate = string_list(raw_profile.get(key))
        profile[key] = candidate or string_list(previous_profile.get(key))

    raw_axes = raw.get("axes", {}) if isinstance(raw.get("axes"), dict) else {}
    previous_axes = previous.get("axes", {})
    axes: dict[str, Any] = {}
    for axis, allowed_levels in AXIS_LEVELS.items():
        candidate = raw_axes.get(axis, {}) if isinstance(raw_axes.get(axis), dict) else {}
        old = previous_axes.get(axis, {}) if isinstance(previous_axes.get(axis), dict) else {}
        level = str(candidate.get("level", "")).strip()
        if level not in allowed_levels:
            level = str(old.get("level", DEFAULT_LEVELS[axis]))
        evidence = string_list(candidate.get("evidence"), limit=5)
        axes[axis] = {
            "level": level,
            "confidence": clamp_confidence(candidate.get("confidence", old.get("confidence", 0.0))),
            "evidence": evidence or string_list(old.get("evidence"), limit=5),
        }

    missing = string_list(raw.get("missing_information"), limit=14)
    return {
        "profile": profile,
        "axes": axes,
        "missing_information": missing,
    }


def estimate_learner_state(
    dialogue: list[dict[str, Any]], previous: dict[str, Any]
) -> dict[str, Any]:
    prompt = f"""
あなたはTOEIC学習支援研究の状態推定モジュールです。
対話だけを根拠に、学習計画の作成に必要なプロフィールと4項目の状態を累積更新してください。
TOEICはListening/Readingの全Partを対象とします。回答にない事実を補わないでください。
英語以外の科目・資格・技能の学習経験も、普段の学び方を知る根拠として扱ってください。
ただし、その経験だけからTOEICの既有知識を推定しないでください。

前回までの状態:
{json.dumps(previous, ensure_ascii=False)}

対話:
{json.dumps(compact_dialogue(dialogue), ensure_ascii=False)}

判定尺度:
- PRIOR_KNOWLEDGE: 初学 / 基礎 / 中級 / 熟達
- MOTIVATION: 低 / 揺れ / 中 / 高
- DIALOGUE_AGENCY: 受動的 / 混合 / 能動的
- CONSTRAINTS: 制約なし / 制約あり / 強い制約

次のJSONだけを返してください。
{{
  "profile": {{
    "current_score": "回答から分かる現在水準。なければ不明",
    "target_score": "目標スコア。なければ不明",
    "deadline": "期限。なければ不明",
    "available_time": "学習可能時間・頻度。なければ不明",
    "weak_areas": ["苦手なPart・技能・学習上の課題"],
    "strengths": ["得意なPart・技能"],
    "current_methods": ["現在または過去の学習方法"],
    "general_learning_methods": ["英語以外も含め、理解・暗記・復習・自己確認・継続のために普段行う方法"],
    "vocabulary_grammar_methods": ["語彙や文法を普段どのように学習しているか"],
    "error_handling": ["問題を間違えたときに行っていること"],
    "review_habits": ["復習の頻度・タイミング・方法"],
    "understanding_checks": ["理解できたかを自分で確認する方法"],
    "learning_difficulties": ["学習中に困ること・続けにくいこと"],
    "available_resources": ["使える教材・環境"],
    "preferences": ["説明・計画・学習方法の希望"],
    "constraints": ["時間・環境・継続上の制約"]
  }},
  "axes": {{
    "PRIOR_KNOWLEDGE": {{"level": "尺度から1つ", "confidence": 0.0, "evidence": ["回答の短い要約"]}},
    "MOTIVATION": {{"level": "尺度から1つ", "confidence": 0.0, "evidence": ["回答の短い要約"]}},
    "DIALOGUE_AGENCY": {{"level": "尺度から1つ", "confidence": 0.0, "evidence": ["回答の短い要約"]}},
    "CONSTRAINTS": {{"level": "尺度から1つ", "confidence": 0.0, "evidence": ["回答の短い要約"]}}
  }},
  "missing_information": ["学習方略を現実的にするため不足する重要情報"]
}}
confidenceは対話からその判断をどれだけ確かに言えるかを0から1で示してください。
""".strip()
    return normalize_state(openai_json(prompt), previous)


def select_treatments(state: dict[str, Any]) -> list[str]:
    axes = state.get("axes", {})
    selected: list[str] = []

    if any(
        float(axes.get(axis, {}).get("confidence", 0.0)) < 0.6
        for axis in APTITUDE_AXES
    ):
        selected.append("VERIFY_INFERENCE")

    mappings = {
        "PRIOR_KNOWLEDGE": {
            "初学": [
                "DETAILED_FEEDBACK",
                "FOUNDATION_FIRST_SEQUENCE",
                "HIGH_SCAFFOLDING",
                "STEPWISE_PRESENTATION",
            ],
            "基礎": [
                "DETAILED_FEEDBACK",
                "FOUNDATION_FIRST_SEQUENCE",
                "GUIDED_SCAFFOLDING",
                "STEPWISE_PRESENTATION",
            ],
            "中級": [
                "GUIDED_FEEDBACK",
                "WEAKNESS_PRIORITY_SEQUENCE",
                "GUIDED_SCAFFOLDING",
                "OVERVIEW_CHOICE_PRESENTATION",
            ],
            "熟達": [
                "CONCISE_FEEDBACK",
                "LEARNER_CONTROLLED_SEQUENCE",
                "FADED_SCAFFOLDING",
                "OVERVIEW_CHOICE_PRESENTATION",
            ],
        },
        "MOTIVATION": {
            "低": ["RAPPORT_SUPPORT"],
            "揺れ": ["EVOKE_CHANGE_TALK", "RAPPORT_SUPPORT"],
            "中": ["EVOKE_CHANGE_TALK", "COLLABORATIVE_PLANNING"],
            "高": ["COLLABORATIVE_PLANNING"],
        },
        "DIALOGUE_AGENCY": {
            "受動的": ["SYSTEM_GUIDED_PLANNING"],
            "混合": ["SHARED_CONTROL_PLANNING"],
            "能動的": ["LEARNER_LED_PLANNING"],
        },
        "CONSTRAINTS": {
            "制約なし": [],
            "制約あり": ["CONSTRAINT_ADAPTATION", "COLLABORATIVE_PLANNING"],
            "強い制約": ["CONSTRAINT_ADAPTATION"],
        },
    }
    for axis, values in mappings.items():
        level = str(axes.get(axis, {}).get("level", DEFAULT_LEVELS[axis]))
        selected.extend(values.get(level, []))

    # 順序を保ったまま重複を除く。
    return list(dict.fromkeys(selected))


def next_question(
    dialogue: list[dict[str, Any]],
    state: dict[str, Any],
    treatments: list[str],
    next_number: int,
) -> dict[str, str]:
    phase = "Opening" if next_number <= OPENING_QUESTIONS else "Body"
    treatment_context = [TREATMENT_DESCRIPTIONS[item] for item in treatments]
    prompt = f"""
あなたはTOEIC全体を対象に、目標達成までの学習方略を一緒に設計する対話担当です。
今は{phase}で、次は全{QUESTION_COUNT}問中の{next_number}問目です。

対話履歴:
{json.dumps(compact_dialogue(dialogue), ensure_ascii=False)}

現在の内部状態:
{json.dumps(state, ensure_ascii=False)}

内部で選ばれた応答方針:
{json.dumps(treatment_context, ensure_ascii=False)}

条件:
- 参加者には適性名、状態尺度、応答方針名、ATIという語を見せない。
- 対話履歴が空の場合、acknowledgementは空文字にしてOpeningの最初の質問だけを返す。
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
- 回答方法が分かりにくい質問に限り、質問文の中へ「例えば、～のように教えてください」と短い例を自然に含める。
- 回答方法が明らかな質問には例を付けない。全質問へ機械的に例を付けない。
- 「回答例：」「例：」という独立した見出しや、質問とは別の回答例欄を作らない。
- 最後の質問でも「次の質問」とは書かない。

次のJSONだけを返してください。
{{
  "acknowledgement": "直前の回答を受け止める1文。不要なら空文字",
  "question": "次の質問1つ",
  "target_axis": "PRIOR_KNOWLEDGE/MOTIVATION/DIALOGUE_AGENCY/CONSTRAINTSのいずれか"
}}
""".strip()
    raw = openai_json(prompt)
    if not isinstance(raw, dict):
        raise RuntimeError("次の質問を生成できませんでした。")
    acknowledgement = str(raw.get("acknowledgement", "")).strip()
    question = str(raw.get("question", "")).strip()
    target_axis = str(raw.get("target_axis", "CONSTRAINTS")).strip()
    if not question:
        raise RuntimeError("次の質問が空でした。")
    if target_axis not in AXIS_LEVELS:
        target_axis = "CONSTRAINTS"
    return {
        "acknowledgement": acknowledgement,
        "question": question,
        "target_axis": target_axis,
    }


def closing_summary_markdown(strategy: dict[str, Any]) -> str:
    """Closingで見せる、変更判断用の短い方略概要を作る。"""
    summary = string_list(strategy.get("closing_summary"), limit=6)
    return "  \n\n".join(summary)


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
            "target_axis": record.get("current_target_axis", ""),
            "question": question,
            "answer": answer,
            "answered_at": now_iso(),
        },
    ]
    state = estimate_learner_state(dialogue, record["latest_state"])
    treatments = select_treatments(state)

    if answered_number >= QUESTION_COUNT:
        temporary = {**record, "dialogue": dialogue, "latest_state": state,
                     "selected_treatments": treatments}
        closing_summary = generate_closing_summary(temporary)
        closing_markdown = closing_summary_markdown(
            {"closing_summary": closing_summary}
        )

        record["messages"].append({"role": "user", "content": answer, "kind": "answer"})
        record["dialogue"] = dialogue
        record["answered_questions"] = answered_number
        record["latest_state"] = state
        record["selected_treatments"] = treatments
        record["state_history"].append({
            "after_question": answered_number,
            "state": state,
            "selected_treatments": treatments,
            "recorded_at": now_iso(),
        })
        record["closing_summary"] = closing_summary
        record["closing_feedback"] = ""
        record["initial_strategy"] = None
        record["status"] = "closing_feedback"
        record["current_question"] = ""
        append_assistant(
            record,
            "ここまでの対話を踏まえ、学習方針を次のようにまとめます。\n\n"
            + closing_markdown,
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

    generated = next_question(dialogue, state, treatments, answered_number + 1)
    assistant_content = question_message(
        generated["acknowledgement"],
        generated["question"],
    )
    record["messages"].append({"role": "user", "content": answer, "kind": "answer"})
    record["dialogue"] = dialogue
    record["answered_questions"] = answered_number
    record["latest_state"] = state
    record["selected_treatments"] = treatments
    record["state_history"].append({
        "after_question": answered_number,
        "state": state,
        "selected_treatments": treatments,
        "recorded_at": now_iso(),
    })
    record["current_question"] = generated["question"]
    record["current_target_axis"] = generated["target_axis"]
    append_assistant(record, assistant_content, "question")


def process_strategy_feedback(record: dict[str, Any], feedback: str) -> None:
    initial = record["initial_strategy"]
    if no_change_requested(feedback):
        final_report = initial
        response = (
            "変更なしとして、この学習方略を最終版にします。\n\n"
            "手法Aはこれで終了です。お疲れさまでした。"
            "続いて、手法Aのアンケートに回答してください。"
        )
    else:
        final_report = generate_learning_strategy_report(
            record,
            feedback=feedback,
            previous_report=initial["report"],
        )
        response = (
            "変更点を反映した学習方略です。\n\n"
            + final_report["report"]
            + "\n\n手法Aはこれで終了です。お疲れさまでした。"
            + "続いて、手法Aのアンケートに回答してください。"
        )
    record["messages"].append({"role": "user", "content": feedback, "kind": "strategy_feedback"})
    record["strategy_feedback"] = feedback
    record["final_strategy"] = final_report
    record["status"] = "complete"
    record["completed_at"] = now_iso()
    append_assistant(record, response, "final_strategy")


def process_closing_feedback(record: dict[str, Any], feedback: str) -> None:
    """Closingへの確認後に初めて詳細な学習提案を生成する。"""
    requested_change = "" if no_change_requested(feedback) else feedback
    final_report = generate_learning_strategy_report(
        record,
        feedback=requested_change,
    )
    if requested_change:
        heading = "Closingへの変更点を反映した学習提案です。"
    else:
        heading = "確認した内容に基づく学習提案です。"
    response = (
        heading
        + "\n\n"
        + final_report["report"]
        + "\n\n手法Aはこれで終了です。お疲れさまでした。"
        + "\n\n続いて、手法Aのアンケートに回答してください。"
    )
    record["messages"].append(
        {"role": "user", "content": feedback, "kind": "closing_feedback"}
    )
    record["closing_feedback"] = feedback
    record["final_strategy"] = final_report
    record["status"] = "complete"
    record["completed_at"] = now_iso()
    append_assistant(record, response, "final_strategy")


def render_messages(record: dict[str, Any]) -> None:
    for message in record.get("messages", []):
        if message.get("kind") == "final_strategy":
            st.markdown(
                '<div id="method-a-final-strategy" style="scroll-margin-top: 1rem;"></div>',
                unsafe_allow_html=True,
            )
        with st.chat_message(message.get("role", "assistant")):
            st.markdown(str(message.get("content", "")))


def scroll_to_final_strategy() -> None:
    components.html(
        """
        <script>
        setTimeout(() => {
          const target = window.parent.document.getElementById('method-a-final-strategy');
          if (target) target.scrollIntoView({behavior: 'smooth', block: 'start'});
        }, 250);
        </script>
        """,
        height=0,
    )


def configure_error_context(participant_id: str) -> None:
    # APIエラーログに実験条件と参加者を記録するための値。
    st.session_state["experiment_participant_id"] = participant_id
    st.session_state["experiment_stage"] = "method_a"
    st.session_state["experiment_condition"] = "adaptive_strategy_dialogue"
    st.session_state["experiment_method_label"] = METHOD_LABEL


def entry_screen() -> None:
    st.title(APP_TITLE)
    st.write(
        "対話を通して、TOEICの目標・期限・学習状況・利用できる時間を整理し、"
        "目標達成に向けた学習方略を作成します。英語問題のテストや演習は行いません。"
    )
    with st.form("method_a_entry"):
        raw_id = st.text_input("参加者ID", placeholder="例：P001")
        consent = st.checkbox("実験説明を確認し、手法Aの実施に同意しました")
        submitted = st.form_submit_button("手法Aを開始・再開", use_container_width=True)

    if not submitted:
        return
    participant_id = safe_participant_id(raw_id)
    if not participant_id:
        st.error("半角英数字、ハイフン、アンダースコアで参加者IDを入力してください。")
        return
    if not consent:
        st.error("説明を確認し、同意欄にチェックしてください。")
        return

    record = load_record(participant_id)
    if record is None:
        try:
            with st.spinner("最初の質問を生成しています…"):
                record = new_record(participant_id)
        except Exception as exc:
            st.error(f"対話を開始できませんでした: {exc}")
            return
    st.session_state["method_a_record"] = record
    configure_error_context(participant_id)
    save_record(record)
    st.rerun()


def app() -> None:
    st.set_page_config(page_title=APP_TITLE, page_icon="🧭", layout="centered")
    if "method_a_record" not in st.session_state:
        entry_screen()
        return

    record = st.session_state["method_a_record"]
    configure_error_context(record["participant_id"])

    st.title(APP_TITLE)
    st.caption(
        f"参加者ID: {record['participant_id']} ・ 質問 {record['answered_questions']}/{record['question_limit']}"
    )
    render_messages(record)
    if st.session_state.pop("method_a_scroll_to_final", False):
        scroll_to_final_strategy()

    retry = st.session_state.get("method_a_retry_input", "")
    if retry:
        st.warning("直前の入力処理が完了していません。下のボタンで同じ入力を再試行できます。")
        if st.button("同じ入力で再試行", use_container_width=True):
            try:
                with st.spinner("応答を生成しています…"):
                    if record["status"] == "dialogue":
                        process_dialogue_answer(record, retry)
                    elif record["status"] == "closing_feedback":
                        process_closing_feedback(record, retry)
                    elif record["status"] == "strategy_feedback":
                        process_strategy_feedback(record, retry)
                st.session_state.pop("method_a_retry_input", None)
                save_record(record)
                if record["status"] == "complete":
                    st.session_state["method_a_scroll_to_final"] = True
                st.rerun()
            except Exception as exc:
                st.error(f"応答を生成できませんでした: {exc}")
        return

    if record["status"] == "dialogue":
        user_input = st.chat_input("回答を入力してください")
    elif record["status"] == "closing_feedback":
        user_input = st.chat_input("Closingへの変更点、または「変更なし」を入力してください")
    elif record["status"] == "strategy_feedback":
        user_input = st.chat_input("学習方略案への意見を入力してください")
    else:
        user_input = None

    if user_input and user_input.strip():
        answer = user_input.strip()
        try:
            spinner_text = (
                "学習提案を生成しています…"
                if record["status"] == "closing_feedback"
                else (
                    "学習方略を修正しています…"
                    if record["status"] == "strategy_feedback"
                    else "回答を整理しています…"
                )
            )
            if record["status"] == "dialogue" and int(record["answered_questions"]) + 1 >= QUESTION_COUNT:
                spinner_text = "Closingを生成しています…"
            with st.spinner(spinner_text):
                if record["status"] == "dialogue":
                    process_dialogue_answer(record, answer)
                elif record["status"] == "closing_feedback":
                    process_closing_feedback(record, answer)
                else:
                    process_strategy_feedback(record, answer)
            save_record(record)
            if record["status"] == "complete":
                st.session_state["method_a_scroll_to_final"] = True
            st.rerun()
        except Exception as exc:
            st.session_state["method_a_retry_input"] = answer
            st.error(f"応答を生成できませんでした: {exc}")

    if record["status"] == "complete" and record.get("final_strategy"):
        st.success("手法Aは終了しました。お疲れさまでした。")
        markdown = record["final_strategy"]["report"]
        st.download_button(
            "最終学習方略をダウンロード",
            data=markdown,
            file_name=f"method_a_strategy_{record['participant_id']}.md",
            mime="text/markdown",
            use_container_width=True,
        )


if __name__ == "__main__":
    app()
