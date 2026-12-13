"""GPTCoach型ATI診断のStreamlitチャットアプリ。"""

from __future__ import annotations

import json
import re

import streamlit as st

import cloud_store
import coverage
import experiment_flow
import learner_graph
import learning_material_ui
import report
from coaching_config import (
    MAX_BODY_TURNS,
    OPENING_TURNS,
)
from interview import (
    PROFILE_FIELDS,
    choose_profile_turn,
    estimate_state,
    generate_turn,
    parse_frequency,
    rebalance_strategy,
    select_strategy,
)
from learner_graph import (
    add_coaching_decision,
    add_utterance,
    new_graph,
    read_json,
    write_json,
)
from learner_store import (
    create_learner,
    list_learners,
    load_learner,
    record_paths,
    update_learner_index,
)
from pretest_integration import (
    enriched_pretest_result,
    normalize_participant_id,
)

PORTAL_METHOD_LABEL = str(st.session_state.get("experiment_method_label", "A"))
st.set_page_config(page_title=f"手法{PORTAL_METHOD_LABEL}", page_icon="🧭", layout="wide")

DIAGNOSIS_DOMAIN = "TOEIC Part 5"


def initial_state() -> dict:
    return {
        "started": False,
        "phase": "Opening",
        # 今回の実験では事前テストも学習教材もTOEIC Part 5に限定する。
        # Openingで学習分野を改めて質問しないよう、最初から確定情報とする。
        "profile": {"name": "学習者", "domain": DIAGNOSIS_DOMAIN},
        "profile_history": [],
        "dialogue": [],
        "historical_dialogue": [],
        "messages": [],
        "pending": None,
        "graph": None,
        "latest_state": None,
        "body_turn": 0,
        "opening_turn": 0,
        "learner_id": None,
        "graph_file": None,
        "session_file": None,
        "reports": [],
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
        "participant_id": "",
        "pretest_result": None,
    }


def state() -> dict:
    if "coach" not in st.session_state:
        st.session_state.coach = initial_state()
    # 更新前に開始したStreamlitセッションとの互換性を保つ。
    st.session_state.coach.setdefault("opening_turn", 0)
    st.session_state.coach.setdefault("profile", {}).setdefault("name", "学習者")
    for key, default in (
        ("lesson_report", None), ("selected_problem_ids", []),
        ("practice_reason", ""), ("practice_guided_explanations", {}),
        ("material_page", "lesson"), ("practice_answers", {}),
        ("practice_score", 0), ("practice_submitted", False),
        ("report_generation_pending", False),
    ):
        st.session_state.coach.setdefault(key, default)
    return st.session_state.coach


def save_runtime(data: dict) -> None:
    payload = {
        "started": data["started"],
        "profile": data["profile"],
        "profile_history": data["profile_history"],
        "dialogue": data["dialogue"],
        "dialogue_history": data["historical_dialogue"] + data["dialogue"],
        "historical_dialogue": data["historical_dialogue"],
        "messages": data["messages"],
        "pending": data["pending"],
        "latest_state": data["latest_state"] or {},
        "phase": data["phase"],
        "body_turn": data["body_turn"],
        "opening_turn": data["opening_turn"],
        "learner_id": data["learner_id"],
        "active_session": (
            data["graph"].get("metadata", {}).get("session") if data["graph"] else None
        ),
        "report": data["report"],
        "lesson_report": data["lesson_report"],
        "selected_problem_ids": data["selected_problem_ids"],
        "practice_reason": data["practice_reason"],
        "practice_guided_explanations": data["practice_guided_explanations"],
        "material_page": data["material_page"],
        "practice_answers": data["practice_answers"],
        "practice_score": data["practice_score"],
        "practice_submitted": data["practice_submitted"],
        "report_generation_pending": data["report_generation_pending"],
        "reports": data["reports"],
        "participant_id": data["participant_id"],
        "pretest_result": data["pretest_result"],
        "learner_graph_file": data["graph_file"].name if data["graph_file"] else None,
        "graph": data["graph"],
    }
    if data["graph_file"] and data["session_file"]:
        if data["graph"]:
            write_json(data["graph_file"], data["graph"])
        write_json(data["session_file"], payload)
        if data["learner_id"]:
            update_learner_index(data["learner_id"], data["profile"])
    participant_id = normalize_participant_id(str(data.get("participant_id", "")))
    if participant_id:
        cloud_store.upsert("adaptive_sessions", participant_id, "session", payload)


def load_cloud_runtime(participant_id: str) -> dict | None:
    payload = cloud_store.get("adaptive_sessions", participant_id, "session")
    if not payload:
        return None
    restored = initial_state()
    for key in restored:
        if key in payload and key not in {"graph_file", "session_file"}:
            restored[key] = payload[key]
    restored["graph"] = payload.get("graph")
    restored["historical_dialogue"] = payload.get("historical_dialogue", [])
    restored["participant_id"] = participant_id
    if restored.get("graph"):
        learner_id = str(payload.get("learner_id") or f"experiment-{participant_id}")
        graph_file, session_file = record_paths(learner_id)
        graph_file.parent.mkdir(parents=True, exist_ok=True)
        restored["learner_id"] = learner_id
        restored["graph_file"] = graph_file
        restored["session_file"] = session_file
        write_json(graph_file, restored["graph"])
        write_json(session_file, payload)
        update_learner_index(learner_id, restored["profile"])
    return restored


def dialogue_context(data: dict) -> list[dict]:
    """過去ログを保存したまま、直近20件と今回分をLLM文脈へ渡す。"""
    return data["historical_dialogue"][-20:] + data["dialogue"]


def graphviz_source(graph: dict) -> str:
    """JSON-LDのノードと参照プロパティをStreamlit表示用DOTへ変換する。"""
    nodes = [node for node in graph.get("@graph", []) if isinstance(node, dict)]
    id_to_dot = {
        node["@id"]: f"n{index}"
        for index, node in enumerate(nodes)
        if isinstance(node.get("@id"), str)
    }
    colors = {
        "lg:Learner": "#DCEBFF",
        "lg:Session": "#E8E8E8",
        "lg:Utterance": "#FFF2CC",
        "lg:CoachingDecision": "#E2F0D9",
        "lg:EvidenceLink": "#FCE4D6",
        "lg:MasteryRecord": "#E4DFEC",
        "lg:MotivationState": "#F4CCCC",
        "lg:DialogueStyleObservation": "#D9EAD3",
        "lg:Goal": "#D0E0E3",
        "lg:SessionConstraint": "#EEEEEE",
    }

    def quoted(value: object) -> str:
        return json.dumps(str(value), ensure_ascii=False)

    def types_of(node: dict) -> list[str]:
        value = node.get("@type", [])
        return value if isinstance(value, list) else [value]

    def short(value: object, limit: int = 42) -> str:
        text = str(value).replace("\n", " ")
        return text if len(text) <= limit else text[:limit - 1] + "…"

    lines = [
        "digraph LearnerGraph {",
        'graph [rankdir="LR", bgcolor="transparent", pad="0.2", nodesep="0.35", ranksep="0.6"];',
        'node [shape="box", style="rounded,filled", fontname="Meiryo", fontsize="10"];',
        'edge [fontname="Meiryo", fontsize="8", color="#777777"];',
    ]
    for node in nodes:
        node_id = node.get("@id")
        if node_id not in id_to_dot:
            continue
        node_types = types_of(node)
        primary_type = next((item for item in node_types if str(item).startswith("lg:")), node_types[0] if node_types else "Node")
        details = []
        for key in ("name", "inDomain", "diagnosticAxis", "stateValue", "level",
                    "selectedStrategy", "direction", "text"):
            if key in node and not isinstance(node[key], (dict, list)):
                details.append(f"{key}: {short(node[key])}")
        label = "\\n".join([str(primary_type).removeprefix("lg:"), short(node_id)] + details[:3])
        fill = colors.get(str(primary_type), "#FFFFFF")
        lines.append(f'{id_to_dot[node_id]} [label={quoted(label)}, fillcolor={quoted(fill)}];')

    for node in nodes:
        source_id = node.get("@id")
        if source_id not in id_to_dot:
            continue
        for predicate, raw_value in node.items():
            if predicate.startswith("@"):
                continue
            values = raw_value if isinstance(raw_value, list) else [raw_value]
            for value in values:
                if isinstance(value, str) and value in id_to_dot:
                    lines.append(
                        f'{id_to_dot[source_id]} -> {id_to_dot[value]} '
                        f'[label={quoted(predicate)}];'
                    )
    lines.append("}")
    return "\n".join(lines)


def begin_new_session(graph: dict) -> str:
    """新旧どちらのlearner_graph.pyでも新しいSessionを開始できるようにする。"""
    if hasattr(learner_graph, "start_new_session"):
        return learner_graph.start_new_session(graph)
    session_id = f"ex:Session_{learner_graph.now().replace(':', '').replace('-', '').replace('+', '_')}"
    graph["@graph"].append({
        "@id": session_id,
        "@type": "lg:Session",
        "startedAt": learner_graph.now(),
    })
    graph.setdefault("metadata", {})["session"] = session_id
    learner_ref = graph["metadata"].get("learner")
    learner_node = next((node for node in graph["@graph"] if node.get("@id") == learner_ref), None)
    if learner_node is not None:
        sessions = learner_node.get("participatedIn", [])
        if isinstance(sessions, str):
            sessions = [sessions]
        sessions.append(session_id)
        learner_node["participatedIn"] = sessions
    return session_id


def add_message(role: str, content: str) -> None:
    state()["messages"].append({"role": role, "content": content})


def participant_facing_closing(message: object) -> str:
    """中核適性名を除去し、各内容を必ず改行した箇条書きにする。"""
    labels = ("既有知識", "動機づけ", "対話の能動性", "学習制約")
    raw_items = message if isinstance(message, list) else [message]
    raw = "\n".join(str(item).strip() for item in raw_items if str(item).strip())
    # LLMが4項目を一行で返しても、内部項目名の直前で分割する。
    raw = re.sub(
        rf"\s+(?=(?:\*\*)?(?:{'|'.join(labels)})(?:\*\*)?\s*[：:])",
        "\n",
        raw,
    )
    items: list[str] = []
    for line in raw.splitlines():
        cleaned = re.sub(
            rf"^(\s*(?:[-*•]|\d+[.)．])\s*)(?:\*\*)?(?:{'|'.join(labels)})(?:\*\*)?\s*[：:]\s*",
            "",
            line,
        )
        cleaned = re.sub(
            rf"^\s*(?:\*\*)?(?:{'|'.join(labels)})(?:\*\*)?\s*[：:]\s*",
            "",
            cleaned,
        )
        neutral_terms = {
            "既有知識": "これまでの理解状況",
            "動機づけ": "目標への取り組み方",
            "対話の能動性": "対話中の質問や確認の様子",
            "学習制約": "学習時の希望",
            "中核適性": "学習状況",
            "ATI": "",
        }
        for source, replacement in neutral_terms.items():
            cleaned = cleaned.replace(source, replacement)
        cleaned = re.sub(r"^\s*(?:[-*•]|\d+[.)．])\s*", "", cleaned).strip()
        # 一つの段落に複数内容が残った場合も、文末ごとに別行へ分ける。
        sentences = re.split(r"(?<=[。！？!?])\s*", cleaned)
        items.extend(sentence.strip() for sentence in sentences if sentence.strip())
    return "\n\n".join(f"- {item}" for item in items)


def generate_profile_turn() -> None:
    data = state()
    # 旧版で作られた未開始状態からでも、診断対象を確実に固定する。
    data["profile"]["domain"] = DIAGNOSIS_DOMAIN
    turn = choose_profile_turn(data["profile"], data["profile_history"])
    updates = turn.get("profile_updates", {})
    if isinstance(updates, dict):
        for key, value in updates.items():
            if key in PROFILE_FIELDS and value not in (None, ""):
                data["profile"][key] = value
    message = str(turn.get("message", "")).strip()
    if message:
        add_message("assistant", message)
    if data["opening_turn"] >= OPENING_TURNS:
        for key in PROFILE_FIELDS:
            data["profile"].setdefault(key, "未確認")
        start_body()
        return
    field = turn.get("target_field")
    if field not in PROFILE_FIELDS:
        field = next((key for key in PROFILE_FIELDS if key not in data["profile"]), "domain")
    question = str(turn.get("question") or f"{PROFILE_FIELDS[field]}を教えてください。").strip()
    add_message("assistant", question)
    data["pending"] = {"kind": "profile", "question": question, "target_field": field}
    save_runtime(data)


def start_body() -> None:
    data = state()
    profile = data["profile"]
    deadline = "" if profile["deadline"] in {"未定", "未確認", "分からない"} else str(profile["deadline"])
    data["graph"] = new_graph(
        str(profile["name"]), str(profile["domain"]), str(profile["goal"]), deadline,
        str(profile["time_per_session"]), parse_frequency(profile["frequency_per_week"]),
    )
    pretest = data.get("pretest_result") or {}
    data["graph"]["@graph"].append({
        "@id": f"ex:PriorKnowledgePretest_{data['graph']['metadata']['session'].split('_')[-1]}",
        "@type": "lg:PriorKnowledgeAssessment",
        "heldBy": data["graph"]["metadata"]["learner"],
        "partOf": data["graph"]["metadata"]["session"],
        "diagnosticAxis": "PRIOR_KNOWLEDGE",
        "assessmentType": "TOEIC Part 5事前テスト",
        "score": pretest.get("score", 0),
        "total": pretest.get("total", 20),
        "accuracy": pretest.get("accuracy", 0.0),
        "level": pretest.get("level", "不明"),
        "participantId": data.get("participant_id", ""),
        "mistakeCount": pretest.get("mistake_count", 0),
        "diagnosticBreakdown": pretest.get("diagnostic_breakdown", {}),
    })
    for item in data["profile_history"]:
        add_utterance(data["graph"], item["question"], item["answer"], "Opening",
                      f"PROFILE_{item['target_field'].upper()}")
    learner_id, graph_file, session_file = create_learner(profile, data["graph"])
    data["learner_id"] = learner_id
    data["graph_file"] = graph_file
    data["session_file"] = session_file
    data["phase"] = "Body"
    data["pending"] = None
    add_message("assistant", "プロフィールを確認できました。現在の適性に合う支援方法を一緒に探します。")
    generate_body_turn()


def generate_body_turn() -> None:
    data = state()
    context = dialogue_context(data)
    data["latest_state"] = estimate_state(
        data["profile"], context, pretest=data.get("pretest_result")
    )
    if data["body_turn"] >= MAX_BODY_TURNS:
        start_closing()
        return
    strategy = select_strategy(data["latest_state"])
    strategy = rebalance_strategy(data["latest_state"], strategy, data["dialogue"])
    turn_number = data["body_turn"] + 1
    turn = generate_turn(
        data["profile"], context, data["latest_state"], strategy, turn_number,
        pretest=data.get("pretest_result"),
    )
    message = str(turn.get("message", "")).strip()
    if message:
        add_message("assistant", message)
    question = str(turn.get("question") or "最近つまずいた場面を具体的に教えてください。").strip()
    add_message("assistant", question)
    data["pending"] = {"kind": "body", "question": question, "strategy": strategy}
    save_runtime(data)


def start_closing() -> None:
    data = state()
    data["phase"] = "GeneratingReport"
    context = dialogue_context(data)
    data["latest_state"] = estimate_state(
        data["profile"], context, pretest=data.get("pretest_result")
    )
    closing = learner_graph.gemini_json(f"""GPTCoach型ATI診断のClosingを行う。
プロフィール:{json.dumps(data['profile'], ensure_ascii=False)}
対話:{json.dumps(context, ensure_ascii=False)}
最新の適性推定:{json.dumps(data['latest_state'], ensure_ascii=False)}
対話中に問題、クイズ、例題、練習課題を提示しない。演習は最終レポートでのみ提示する。
内部では既有知識、動機づけ、対話の能動性、学習制約を考慮し、対話から得た内容を一度に要約する。
断定せず、観測できた内容と推定を区別する。利用者への確認質問は行わない。
参加者には診断の内部構造を知らせない。要約内で「既有知識」「動機づけ」「対話の能動性」「学習制約」「中核適性」「ATI」という名称を使わない。
どの内容がどの診断項目に対応するかを示す見出しやラベルも付けず、自然な振り返りをMarkdownの箇条書きとして改行して示す。
JSONのみ: {{"message":["項目名を付けない振り返り1","振り返り2","振り返り3","振り返り4"]}}""")
    message = participant_facing_closing(closing.get("message", ""))
    if message:
        add_message("assistant", message)
    add_message("assistant", "対話のまとめが完了しました。\n\n学習提案を生成しています。")
    data["pending"] = None
    data["report_generation_pending"] = True
    save_runtime(data)


def accept_answer(answer: str) -> None:
    data = state()
    pending = data["pending"]
    add_message("user", answer)
    if pending["kind"] == "profile":
        data["profile_history"].append({
            "question": pending["question"], "answer": answer,
            "target_field": pending["target_field"],
        })
        data["opening_turn"] += 1
        data["pending"] = None
        generate_profile_turn()
    elif pending["kind"] == "pretest_reflection":
        utterance_id = add_utterance(
            data["graph"], pending["question"], answer, "Body", "PRIOR_KNOWLEDGE"
        )
        add_coaching_decision(
            data["graph"], utterance_id, "VERIFY_INFERENCE",
            "事前テストの誤答理由を本人の説明から確認する", data["latest_state"] or {},
        )
        data["dialogue"].append({
            "question": pending["question"], "answer": answer,
            "target_axis": "PRIOR_KNOWLEDGE", "strategy": "VERIFY_INFERENCE",
            "utterance_id": utterance_id,
            "session_id": data["graph"]["metadata"]["session"],
            "evidence_type": "PRETEST_ERROR_REFLECTION",
        })
        data["pretest_result"]["reflection_question"] = pending["question"]
        data["pretest_result"]["reflection_answer"] = answer
        data["body_turn"] += 1
        data["pending"] = None
        save_runtime(data)
        generate_body_turn()
    elif pending["kind"] == "body":
        strategy = pending["strategy"]
        axis = str(strategy.get("target_axis", "PRIOR_KNOWLEDGE"))
        utterance_id = add_utterance(data["graph"], pending["question"], answer, "Body", axis)
        add_coaching_decision(
            data["graph"], utterance_id, str(strategy.get("strategy", "VERIFY_INFERENCE")),
            str(strategy.get("rationale", "")), data["latest_state"],
        )
        data["dialogue"].append({
            "question": pending["question"], "answer": answer, "target_axis": axis,
            "strategy": strategy.get("strategy"), "utterance_id": utterance_id,
            "session_id": data["graph"]["metadata"]["session"],
        })
        data["body_turn"] += 1
        data["pending"] = None
        if data["body_turn"] >= MAX_BODY_TURNS:
            start_closing()
        else:
            generate_body_turn()
    else:
        # 更新前にClosing確認質問まで進んだセッションとの互換処理。
        utterance_id = add_utterance(data["graph"], pending["question"], answer,
                                     "Closing", "SUMMARY_CONFIRMATION")
        data["dialogue"].append({
            "question": pending["question"], "answer": answer,
            "target_axis": "SUMMARY_CONFIRMATION", "utterance_id": utterance_id,
            "session_id": data["graph"]["metadata"]["session"],
        })
        data["phase"] = "GeneratingReport"
        data["pending"] = None
        data["report_generation_pending"] = True
        add_message("assistant", "学習提案を生成しています。")
        save_runtime(data)


def generate_learning_report(data: dict) -> None:
    """Closing直後に分析と教材生成を実行し、画面表示用の状態へ同期する。"""
    if not data.get("graph_file") or not data.get("session_file"):
        raise RuntimeError("対話記録が準備できていません。")
    coverage.main(data["graph_file"])
    data["graph"] = read_json(data["graph_file"])
    report.main(data["graph_file"], data["session_file"])
    saved = read_json(data["session_file"], {})
    if not saved.get("report"):
        raise RuntimeError("学習提案を生成できませんでした。")
    for key in (
        "report", "lesson_report", "selected_problem_ids", "practice_reason",
        "practice_guided_explanations", "material_page", "practice_answers",
        "practice_score", "practice_submitted",
    ):
        if key in saved:
            data[key] = saved[key]
    add_message(
        "assistant",
        "学習提案を作成しました。\n\n「学習提案」タブから、解説を順番に確認してください。",
    )
    save_runtime(data)


def resume_learner(learner_id: str, participant_id: str = "") -> None:
    """既存学習者の全記録を保持したまま新しい診断Sessionを開始する。"""
    graph, saved, graph_file, session_file = load_learner(learner_id)
    data = initial_state()
    linked_participant_id = str(saved.get("participant_id") or participant_id)
    pretest_result = saved.get("pretest_result") or enriched_pretest_result(linked_participant_id)
    if not pretest_result:
        raise ValueError("先に事前テストを受験し、同じ参加者IDを入力してください。")
    data.update({
        "started": True,
        "phase": "Body",
        "profile": saved.get("profile", {}),
        "historical_dialogue": saved.get("dialogue_history", saved.get("dialogue", [])),
        "graph": graph,
        "learner_id": learner_id,
        "graph_file": graph_file,
        "session_file": session_file,
        "reports": list(saved.get("reports", [])),
        "participant_id": linked_participant_id,
        "pretest_result": pretest_result,
    })
    data["profile"]["domain"] = DIAGNOSIS_DOMAIN
    old_report = saved.get("report")
    if old_report:
        old_session = saved.get("active_session")
        if not any(item.get("session_id") == old_session for item in data["reports"]):
            data["reports"].append({"session_id": old_session, "report": old_report})
    begin_new_session(graph)
    data["messages"] = [{
        "role": "assistant",
        "content": f"{data['profile'].get('name', '学習者')}さん、おかえりなさい。前回までの対話を引き継いで診断を始めます。",
    }]
    st.session_state.coach = data
    save_runtime(data)
    generate_body_turn()


EXPERIMENT_MODE = bool(st.session_state.get("experiment_mode"))
PORTAL_PARTICIPANT_ID = str(st.session_state.get("experiment_participant_id", ""))
PORTAL_STAGE = str(st.session_state.get("experiment_stage", ""))
if EXPERIMENT_MODE:
    token = f"{PORTAL_PARTICIPANT_ID}:{PORTAL_STAGE}:adaptive"
    if st.session_state.get("adaptive_experiment_token") != token:
        restored = load_cloud_runtime(PORTAL_PARTICIPANT_ID)
        st.session_state.coach = restored or initial_state()
        st.session_state.coach["participant_id"] = PORTAL_PARTICIPANT_ID
        if not st.session_state.coach.get("pretest_result"):
            st.session_state.coach["pretest_result"] = enriched_pretest_result(
                PORTAL_PARTICIPANT_ID
            )
        st.session_state.adaptive_experiment_token = token
data = state()
st.title(f"🧭 手法{PORTAL_METHOD_LABEL}")
st.caption(
    f"事前テストの結果を踏まえて、学習状況について対話します。"
    f"質問は{OPENING_TURNS + MAX_BODY_TURNS}回で、最後にまとめを表示します。"
)

with st.sidebar:
    st.header("参加者")
    if not EXPERIMENT_MODE:
        if (learner_graph.GEMINI_API_KEY
                and learner_graph.GEMINI_API_KEY != "ここにGemini APIキーを入力"):
            st.success("APIキーを使用できます。")
        else:
            st.error("APIキーを設定してください。")
    participant_input = st.text_input(
        "事前テストの参加者ID",
        value=PORTAL_PARTICIPANT_ID if EXPERIMENT_MODE else str(data.get("participant_id", "")),
        disabled=EXPERIMENT_MODE or bool(data["started"]),
        help="事前テストで使用した参加者IDと同じ値を入力してください。",
    )
    if not data["started"]:
        data["participant_id"] = normalize_participant_id(participant_input)
        data["pretest_result"] = enriched_pretest_result(data["participant_id"])
    if data.get("pretest_result"):
        pretest = data["pretest_result"]
        st.success(f"事前テスト確認済み：{pretest['score']} / {pretest['total']}")
    else:
        st.warning("学習対話の前にPart 5事前テストを完了してください。")
        st.code("streamlit run scordia_reading_diagnosis_app.py", language="powershell")
    if not EXPERIMENT_MODE:
        st.write(f"現在のフェーズ: **{data['phase']}**")
    if data["learner_id"]:
        st.caption(f"記録ID: `{data['learner_id']}`")
    if not EXPERIMENT_MODE and st.button("新しい学習者を登録", use_container_width=True):
        st.session_state.coach = initial_state()
        st.rerun()
    learners = [] if EXPERIMENT_MODE else list_learners()
    if learners:
        st.divider()
        st.subheader("既存学習者")
        labels = {
            item["learner_id"]: f"{item.get('name', '学習者')}｜{item.get('domain', '未確認')}｜{item['learner_id']}"
            for item in learners
        }
        selected_id = st.selectbox(
            "再診断する学習者",
            options=list(labels),
            format_func=lambda learner_id: labels[learner_id],
        )
        if st.button("選択した学習者で新しい診断", type="primary", use_container_width=True):
            try:
                with st.spinner("前回までの記録を読み込んでいます…"):
                    resume_learner(selected_id, data.get("participant_id", ""))
                st.rerun()
            except Exception as exc:
                st.error(f"既存記録を開始できませんでした: {exc}")

chat_tab, report_tab, graph_tab = st.tabs(["対話", "学習提案", "記録"])

with chat_tab:
    for message in data["messages"]:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
    if not data["started"]:
        start_requested = EXPERIMENT_MODE or st.button(
            "学習対話を開始", type="primary", use_container_width=True
        )
        if start_requested:
            if not data.get("pretest_result"):
                st.error("事前テストの受験記録が見つかりません。同じ参加者IDで事前テストを完了してください。")
            else:
                data["started"] = True
                opening_message = (
                    "TOEIC Part 5の事前テスト結果を確認しました。"
                    "目標や現在の状況を伺い、合う支援方法を一緒に考えます。"
                )
                add_message("assistant", opening_message)
                try:
                    with st.spinner("対話を開始しています…"):
                        generate_profile_turn()
                except Exception as exc:
                    # 質問を生成できなかった場合に、started=True / pending=None の
                    # 操作不能な状態を残さない。開始ボタンから再試行できるように戻す。
                    data["started"] = False
                    if (data["messages"]
                            and data["messages"][-1].get("content") == opening_message):
                        data["messages"].pop()
                    st.error(f"対話を開始できませんでした: {exc}")
                else:
                    st.rerun()
    elif data.get("report_generation_pending"):
        try:
            with st.spinner("学習提案を生成しています…"):
                generate_learning_report(data)
            data["report_generation_pending"] = False
            data["phase"] = "Complete"
            save_runtime(data)
            st.rerun()
        except Exception as exc:
            data["report_generation_pending"] = False
            data["phase"] = "Complete"
            save_runtime(data)
            st.error(f"学習提案を生成できませんでした: {exc}")
    elif data["phase"] != "Complete" and data["pending"]:
        if answer := st.chat_input("回答を入力してください"):
            try:
                spinner_text = (
                    "学習提案を生成しています…"
                    if data["pending"].get("kind") == "closing"
                    else "次の応答を考えています…"
                )
                with st.spinner(spinner_text):
                    accept_answer(answer.strip())
                st.rerun()
            except Exception as exc:
                st.error(f"応答を生成できませんでした: {exc}")
    elif data["phase"] != "Complete" and not data["pending"]:
        # 旧版で質問生成に失敗したセッションなどを、画面上から復旧する。
        st.warning("次の質問が生成されていません。質問生成を再試行してください。")
        if st.button("質問生成を再試行", type="primary", use_container_width=True):
            try:
                with st.spinner("質問を生成しています…"):
                    if data["phase"] == "Opening":
                        generate_profile_turn()
                    elif data["phase"] == "Body":
                        generate_body_turn()
                    else:
                        start_closing()
                st.rerun()
            except Exception as exc:
                st.error(f"質問を生成できませんでした: {exc}")

with graph_tab:
    graph = data["graph"]
    if EXPERIMENT_MODE:
        st.info("対話記録は参加者IDに紐づけて保存されています。")
    elif graph:
        st.subheader("分析結果のナレッジグラフ")
        st.caption("ノードは学習者・発話・推定・処遇を、矢印はそれらの根拠関係を表します。")
        st.graphviz_chart(graphviz_source(graph), use_container_width=True)
        with st.expander("JSON-LDの内容を表示"):
            st.json(graph)
        st.download_button("JSON-LDをダウンロード", json.dumps(graph, ensure_ascii=False, indent=2),
                           "learner-graph-instance.jsonld", "application/ld+json")
    else:
        st.info("Openingが完了するとグラフが作成されます。")

with report_tab:
    if not data["graph_file"] or not read_json(data["graph_file"]):
        st.info("先に対話を進めてください。")
    else:
        if not EXPERIMENT_MODE and st.button("発話を分析", use_container_width=True):
            try:
                with st.spinner("発話から適性を推定しています…"):
                    coverage.main(data["graph_file"])
                data["graph"] = read_json(data["graph_file"])
                save_runtime(data)
                st.success("分析結果をJSON-LDへ保存しました。")
                st.info("「学習者グラフ」タブで分析結果を可視化できます。")
            except Exception as exc:
                st.error(f"分析できませんでした: {exc}")
        report_button_label = "学習提案を作成" if EXPERIMENT_MODE else "ATIレポートを生成"
        if not data.get("report") and st.button(
            report_button_label, type="primary", use_container_width=True
        ):
            try:
                with st.spinner("学習提案を作成しています…"):
                    generate_learning_report(data)
                st.success("レポートを生成しました。")
                st.rerun()
            except Exception as exc:
                st.error(f"レポートを生成できませんでした: {exc}")
        saved = read_json(data["session_file"], {})
        if data.get("report") or saved.get("report"):
            if not data.get("report"):
                for key in (
                    "report", "lesson_report", "selected_problem_ids", "practice_reason",
                    "practice_guided_explanations", "material_page", "practice_answers",
                    "practice_score", "practice_submitted",
                ):
                    if key in saved:
                        data[key] = saved[key]
            next_callback = None
            if EXPERIMENT_MODE:
                next_callback = lambda: experiment_flow.advance(
                    PORTAL_PARTICIPANT_ID, PORTAL_STAGE
                )
            learning_material_ui.render_learning_material(
                data,
                save_runtime,
                f"adaptive_{PORTAL_PARTICIPANT_ID}_{PORTAL_STAGE}",
                "ati-coaching-report.md",
                next_callback,
            )
        reports = saved.get("reports", [])
        if reports:
            with st.expander(f"過去のレポート（{len(reports)}件）"):
                for item in reversed(reports):
                    st.markdown(f"#### {item.get('session_id', '過去セッション')}")
                    st.markdown(item.get("report", ""))
