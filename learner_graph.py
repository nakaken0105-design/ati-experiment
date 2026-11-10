"""学習者グラフJSON-LDの共通処理（標準ライブラリのみ）。"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

BASE_DIR = Path(__file__).resolve().parent
# CLI版を使用した場合も、セッション記録は学習者記録用フォルダへ保存する。
SESSION_FILE = BASE_DIR / "learner_records" / "cli-session.json"
GRAPH_FILE = BASE_DIR / "learner-graph-instance.jsonld"
ONTOLOGY_FILE = BASE_DIR / "learner-graph-ontology.jsonld"


def configured_secret(name: str, default: str = "") -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    try:
        import streamlit as st

        return str(st.secrets.get(name, default)).strip()
    except Exception:
        return default

# Gemini APIキーをここに直接入力してください。
GEMINI_API_KEY = configured_secret("GEMINI_API_KEY", "ここにGemini APIキーを入力")
CONTEXT = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "schema": "https://schema.org/",
    "lg": "https://example.org/learner-graph#",
    "ex": "https://example.org/instance#",
    "label": "rdfs:label",
    "name": "schema:name",
    **{key: {"@id": f"lg:{key}", "@type": "@id"} for key in (
        "heldBy", "aboutConcept", "prerequisiteOf", "relatedTo", "hasGoal",
        "targetConcept", "hasConstraint", "participatedIn", "partOf", "occursIn",
        "fromUtterance", "evidenceFor", "hasMotivationState",
        "hasDialogueStyleObservation", "usedBy", "employsStrategy",
        "basedOnUtterance")},
    "level": {"@id": "lg:level", "@type": "xsd:float"},
    "confidence": {"@id": "lg:confidence", "@type": "xsd:float"},
    "frequency": {"@id": "lg:frequency", "@type": "xsd:float"},
    "frequencyPerWeek": {"@id": "lg:frequencyPerWeek", "@type": "xsd:integer"},
    "deadline": {"@id": "lg:deadline", "@type": "xsd:date"},
    "updatedAt": {"@id": "lg:updatedAt", "@type": "xsd:dateTime"},
    "timestamp": {"@id": "lg:timestamp", "@type": "xsd:dateTime"},
    **{key: f"lg:{key}" for key in (
        "inDomain", "timePerSession", "trend", "text", "direction", "rationale",
        "changeTalkStrength", "commitmentLevel", "styleValue",
        "diagnosticAxis", "selectedStrategy", "verificationStatus", "stateValue")},
}


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def slug(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_\-\u3040-\u30ff\u3400-\u9fff]", "_", value.strip())
    return cleaned.strip("_") or "unknown"


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with path.open(encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError:
        return default


def write_json(path: Path, value: Any) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
        file.write("\n")


def new_graph(learner_name: str, domain: str, goal: str, deadline: str,
              time_per_session: str, frequency: int) -> dict[str, Any]:
    learner = f"ex:Learner_{slug(learner_name)}"
    session = f"ex:Session_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    nodes = [
        {"@id": learner, "@type": ["lg:Learner", "schema:Person"], "name": learner_name,
         "hasGoal": "ex:Goal_1", "hasConstraint": "ex:Constraint_1", "participatedIn": session},
        {"@id": "ex:Goal_1", "@type": "lg:Goal", "inDomain": domain,
         "targetDescription": goal, **({"deadline": deadline} if deadline else {})},
        {"@id": "ex:Constraint_1", "@type": "lg:SessionConstraint",
         "timePerSession": time_per_session, "frequencyPerWeek": frequency},
        {"@id": session, "@type": "lg:Session"},
    ]
    return {"@context": CONTEXT, "metadata": {"learner": learner, "session": session}, "@graph": nodes}


def start_new_session(graph: dict[str, Any]) -> str:
    """既存学習者グラフへ新しい診断セッションを追記する。"""
    session_id = f"ex:Session_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
    graph["@graph"].append({"@id": session_id, "@type": "lg:Session", "startedAt": now()})
    graph.setdefault("metadata", {})["session"] = session_id
    learner_id = graph["metadata"].get("learner")
    learner_node = next((node for node in graph["@graph"] if node.get("@id") == learner_id), None)
    if learner_node is not None:
        sessions = learner_node.get("participatedIn", [])
        if isinstance(sessions, str):
            sessions = [sessions]
        if session_id not in sessions:
            sessions.append(session_id)
        learner_node["participatedIn"] = sessions
    return session_id


def add_utterance(graph: dict[str, Any], question: str, answer: str, phase: str,
                  diagnostic_axis: str = "") -> str:
    utterance_id = f"ex:Utterance_{sum(node.get('@type') == 'lg:Utterance' for node in graph['@graph']) + 1}"
    graph["@graph"].append({
        "@id": utterance_id, "@type": "lg:Utterance",
        "partOf": graph["metadata"]["session"], "occursIn": f"lg:{phase}Phase",
        "prompt": question, "text": answer, "diagnosticAxis": diagnostic_axis,
        "timestamp": now(),
    })
    return utterance_id


def add_coaching_decision(graph: dict[str, Any], utterance: str, strategy: str,
                          rationale: str, state_snapshot: dict[str, Any]) -> str:
    """状態推定に基づく処遇選択を追跡可能なノードとして保存する。"""
    number = sum(node.get("@type") == "lg:CoachingDecision" for node in graph["@graph"]) + 1
    node_id = f"ex:CoachingDecision_{number}"
    graph["@graph"].append({
        "@id": node_id,
        "@type": "lg:CoachingDecision",
        "basedOnUtterance": utterance,
        "selectedStrategy": strategy,
        "rationale": rationale,
        "stateSnapshot": state_snapshot,
        "updatedAt": now(),
    })
    return node_id


def add_evidence(graph: dict[str, Any], utterance: str, target: str,
                 direction: str, rationale: str) -> None:
    number = sum(node.get("@type") == "lg:EvidenceLink" for node in graph["@graph"]) + 1
    graph["@graph"].append({"@id": f"ex:Evidence_{number}", "@type": "lg:EvidenceLink",
                            "fromUtterance": utterance, "evidenceFor": target,
                            "direction": direction, "rationale": rationale})


def gemini_json(prompt: str) -> Any:
    if not GEMINI_API_KEY or GEMINI_API_KEY == "ここにGemini APIキーを入力":
        raise RuntimeError("learner_graph.py の GEMINI_API_KEY にAPIキーを入力してください。")
    client = genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(
            timeout=60_000,
            client_args={"trust_env": False},
            async_client_args={"trust_env": False},
            retry_options=types.HttpRetryOptions(attempts=2),
        ),
    )
    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash", contents=prompt
        )
        text = response.text.strip()
    except Exception as exc:
        error_text = str(exc)
        if "429" in error_text or "RESOURCE_EXHAUSTED" in error_text:
            raise RuntimeError(
                "Gemini APIの利用上限またはクレジット残高に達しています。"
                "Google AI Studioで利用状況と請求設定を確認してください。"
            ) from exc
        raise RuntimeError(f"Gemini APIへの接続または認証に失敗しました: {exc}") from exc
    finally:
        client.close()
    if "```" in text:
        text = text.split("```", 2)[1].removeprefix("json").strip()
    return json.loads(text)


def validate_graph(graph: dict[str, Any]) -> None:
    if not isinstance(graph.get("@context"), dict) or not isinstance(graph.get("@graph"), list):
        raise ValueError("JSON-LDには @context オブジェクトと @graph 配列が必要です。")
    ids = [node.get("@id") for node in graph["@graph"] if "@id" in node]
    if any(not isinstance(value, str) for value in ids):
        raise ValueError("@id は文字列でなければなりません。")
