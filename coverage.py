"""発話ごとに動的学習者状態を推定し、EvidenceLink付きでABoxへ記録する。"""

from __future__ import annotations

from pathlib import Path

from coaching_config import ATI_APTITUDE_AXES
from learner_graph import (
    GRAPH_FILE,
    add_evidence,
    gemini_json,
    now,
    read_json,
    slug,
    validate_graph,
    write_json,
)

STRATEGIES = {
    "rehearsal": "lg:Rehearsal",
    "organization": "lg:Organization",
    "elaboration": "lg:Elaboration",
    "monitoring": "lg:Monitoring",
    "planning": "lg:Planning",
    "affective": "lg:AffectiveControl",
    "social": "lg:SocialCooperation",
    "none": "lg:NoObservedStrategy",
}


def clamp(value: object) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


def analyze(utterance: dict, previous: list[dict]) -> dict:
    """発話に明示された証拠だけを用いて状態を更新する。"""
    return gemini_json(f"""学習者の最新発話をATIの適性情報として分析する。
目的は処遇への反応を予測することであり、自己調整学習尺度や固定的な学習スタイル分類は使わない。
ATI適性軸: {ATI_APTITUDE_AXES}
直前までの発話: {previous[-4:]}
最新の質問: {utterance.get('prompt', '')}
最新の回答: {utterance.get('text', '')}

JSONのみ:
{{
"concept":{{"observed":true,"name":"概念名","level":0.0,"confidence":0.0,
"trend":"上昇|維持|下降|不明","rationale":"発話中の根拠"}},
"motivation":{{"observed":true,"change_talk":"低|中|高|不明",
"commitment":"低|中|高|不明","confidence":0.0,"rationale":"根拠"}},
"dialogue_agency":{{"observed":true,"value":"受動的|混合|能動的|不明",
"confidence":0.0,"rationale":"根拠"}},
"strategy_usage":{{"observed":true,
"strategy":"rehearsal|organization|elaboration|monitoring|planning|affective|social|none",
"frequency":0.0,"confidence":0.0,"rationale":"根拠"}},
"needs_confirmation":true,
"confirmation_question":"不確かな重要推定を本人に確認する質問"
}}
発話から判断できない項目はobserved=false、値は「不明」、confidence=0とする。
能力・性格を1発話だけで断定しない。""")


def add_inference(graph: dict, utterance_id: str, node: dict, rationale: str,
                  direction: str = "観測") -> None:
    graph["@graph"].append(node)
    add_evidence(graph, utterance_id, node["@id"], direction, rationale)


def main(graph_file: Path = GRAPH_FILE) -> None:
    graph = read_json(graph_file)
    if not graph:
        raise SystemExit("先に interview.py を実行してください。")
    validate_graph(graph)
    learner = graph["metadata"]["learner"]
    utterances = [
        node for node in graph["@graph"]
        if node.get("@type") == "lg:Utterance"
        and not str(node.get("diagnosticAxis", "")).startswith("PROFILE_")
    ]
    analyzed = {
        node.get("fromUtterance") for node in graph["@graph"]
        if node.get("@type") == "lg:EvidenceLink"
    }
    previous: list[dict] = []

    for utterance in utterances:
        if utterance["@id"] in analyzed:
            previous.append(utterance)
            continue
        try:
            result = analyze(utterance, previous)
        except (RuntimeError, ValueError) as exc:
            print(f"分析できませんでした ({utterance['@id']}): {exc}")
            break
        stamp = now()
        suffix = utterance["@id"].split("_")[-1]

        concept = result.get("concept", {})
        if concept.get("observed") and concept.get("name"):
            concept_id = f"ex:Concept_{slug(str(concept['name']))}"
            if not any(node.get("@id") == concept_id for node in graph["@graph"]):
                graph["@graph"].append({"@id": concept_id, "@type": "lg:Concept",
                                        "label": str(concept["name"])})
            mastery_id = f"ex:Mastery_{suffix}"
            add_inference(graph, utterance["@id"], {
                "@id": mastery_id, "@type": "lg:MasteryRecord", "heldBy": learner,
                "aboutConcept": concept_id, "level": clamp(concept.get("level")),
                "confidence": clamp(concept.get("confidence")),
                "trend": concept.get("trend", "不明"), "updatedAt": stamp,
            }, str(concept.get("rationale", "")), str(concept.get("trend", "観測")))

        motivation = result.get("motivation", {})
        if motivation.get("observed"):
            add_inference(graph, utterance["@id"], {
                "@id": f"ex:Motivation_{suffix}", "@type": "lg:MotivationState",
                "changeTalkStrength": motivation.get("change_talk", "不明"),
                "commitmentLevel": motivation.get("commitment", "不明"),
                "confidence": clamp(motivation.get("confidence")), "updatedAt": stamp,
            }, str(motivation.get("rationale", "")))

        agency = result.get("dialogue_agency", {})
        if agency.get("observed"):
            add_inference(graph, utterance["@id"], {
                "@id": f"ex:DialogueAgency_{suffix}",
                "@type": "lg:DialogueStyleObservation",
                "styleValue": agency.get("value", "不明"),
                "confidence": clamp(agency.get("confidence")), "updatedAt": stamp,
            }, str(agency.get("rationale", "")))

        usage = result.get("strategy_usage", {})
        if usage.get("observed") and usage.get("strategy") != "none":
            add_inference(graph, utterance["@id"], {
                "@id": f"ex:StrategyUsage_{suffix}", "@type": "lg:StrategyUsage",
                "usedBy": learner,
                "employsStrategy": STRATEGIES.get(str(usage.get("strategy")), "lg:NoObservedStrategy"),
                "frequency": clamp(usage.get("frequency")),
                "confidence": clamp(usage.get("confidence")), "updatedAt": stamp,
            }, str(usage.get("rationale", "")))

        if result.get("needs_confirmation"):
            graph["@graph"].append({
                "@id": f"ex:VerificationNeed_{suffix}", "@type": "lg:VerificationNeed",
                "fromUtterance": utterance["@id"],
                "verificationStatus": "未確認",
                "question": str(result.get("confirmation_question", "")),
            })
        write_json(graph_file, graph)
        previous.append(utterance)
        print(f"分析済み: {utterance['@id']}")
    print(f"動的状態と根拠を {graph_file.name} に保存しました。")


if __name__ == "__main__":
    main()
