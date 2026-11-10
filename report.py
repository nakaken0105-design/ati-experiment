"""Closing: GPTCoach型ATIの適性・処遇履歴から根拠付きレポートを生成する。"""

import json
from collections import Counter
from pathlib import Path

from learner_graph import GRAPH_FILE, SESSION_FILE, gemini_json, read_json, write_json
from extract_scordia_practice import infer_tags

PRACTICE_BANK_FILE = Path(__file__).with_name("question_data") / "scordia_practice_bank.json"
TOTAL_PROBLEM_COUNT = 10


def load_practice_bank() -> list[dict]:
    bank = read_json(PRACTICE_BANK_FILE, {})
    questions = bank.get("questions", []) if isinstance(bank, dict) else []
    if not questions:
        raise RuntimeError("Scordia練習問題バンクを読み込めませんでした。")
    return questions


def normalize_ids(requested: list[str], valid_ids: list[str], count: int) -> list[str]:
    selected = []
    for item in requested:
        if item in valid_ids and item not in selected:
            selected.append(item)
    for item in valid_ids:
        if len(selected) >= count:
            break
        if item not in selected:
            selected.append(item)
    return selected[:count]


def part5_candidates(questions: list[dict], pretest: dict, limit: int = 80) -> tuple[list[dict], list[str]]:
    """事前テストの誤答タグに近いPart 5問題だけをLLMの候補にする。"""
    weakness_counts = Counter()
    for mistake in pretest.get("mistakes", []):
        tags = mistake.get("tags") or infer_tags(
            str(mistake.get("category") or "文法"),
            str(mistake.get("question", "")),
            str(mistake.get("explanation", "")),
        )
        weakness_counts.update(tag for tag in tags if tag not in {"文法", "語彙"})
    part5 = [question for question in questions if question.get("part") == "Part 5"]
    if not weakness_counts:
        return part5[:limit], []
    ranked = sorted(
        part5,
        key=lambda question: (
            -sum(weakness_counts[tag] for tag in question.get("tags", []) if tag in weakness_counts),
            question["id"],
        ),
    )
    matched = [
        question for question in ranked
        if any(tag in weakness_counts for tag in question.get("tags", []))
    ]
    return (matched or ranked)[:limit], [tag for tag, _ in weakness_counts.most_common()]


def select_practice(result: dict, questions: list[dict],
                    preferred_part5_ids: list[str] | None = None) -> tuple[list[dict], dict]:
    part5 = [q for q in questions if q.get("part") == "Part 5"]
    if len(part5) < TOTAL_PROBLEM_COUNT:
        raise RuntimeError("Part 5の必要な問題数を問題バンクから取得できません。")
    raw5 = result.get("selected_part5_ids", [])
    raw5 = raw5 if isinstance(raw5, list) else []
    valid_part5_ids = [q["id"] for q in part5]
    fallback_part5_ids = [
        problem_id for problem_id in (preferred_part5_ids or valid_part5_ids)
        if problem_id in valid_part5_ids
    ]
    ids5 = normalize_ids([str(x) for x in raw5], fallback_part5_ids, TOTAL_PROBLEM_COUNT)
    by_id = {q["id"]: q for q in questions}
    selected = [by_id[item] for item in ids5]
    return selected, {"part5_ids": ids5}


def build_practice_section(selected: list[dict], reason: str) -> str:
    lines = [
        "## 約20分の練習問題",
        "",
        "Scordiaの練習問題セットから、診断結果に応じてPart 5を10問選択しています。",
        f"選択理由：{reason or '既有知識と対話で確認したつまずきに合わせて選択しました。'}",
        "10問すべてを解いてから、後半の解答・解説を確認してください。",
        "",
    ]
    lines.extend(["### Part 5", ""])
    for number, question in enumerate(selected, 1):
        part = question["part"]
        lines.extend([f"#### 問{number}", ""])
        lines.extend([question["question"], ""])
        for index, choice in enumerate(question["choices"]):
            lines.append(f"- ({chr(65 + index)}) {choice}")
        lines.extend(["", f"出典：[Scordia {part} 練習問題セット]({question['source_url']})", ""])

    lines.extend(["## 解答・解説（10問を解いた後に確認）", ""])
    for number, question in enumerate(selected, 1):
        answer = int(question["answer"])
        lines.extend([
            f"### 問{number}の解答", "",
            f"正解：({chr(64 + answer)}) {question['choices'][answer - 1]}",
            "", question["explanation"], "",
        ])
    lines.extend([
        "## 20分学習の完了チェック", "",
        "- 解いた問題数：___ / 10",
        "- 間違えた問題：___",
        "- まだ説明できない点：___",
        "- 次に復習する内容：___",
    ])
    return "\n".join(lines)


def main(graph_file: Path = GRAPH_FILE, session_file: Path = SESSION_FILE) -> None:
    graph = read_json(graph_file)
    if not graph:
        raise SystemExit("先に interview.py と coverage.py を実行してください。")
    relevant_types = {
        "lg:MasteryRecord", "lg:MotivationState", "lg:DialogueStyleObservation",
        "lg:StrategyUsage", "lg:EvidenceLink", "lg:Goal", "lg:SessionConstraint",
        "lg:CoachingDecision", "lg:VerificationNeed", "lg:Learner", "lg:Concept",
        "lg:Utterance", "lg:PriorKnowledgeAssessment",
    }

    def is_relevant(node: dict) -> bool:
        node_types = node.get("@type", [])
        node_types = [node_types] if isinstance(node_types, str) else node_types
        return bool(relevant_types.intersection(node_types))

    relevant = [node for node in graph["@graph"] if is_relevant(node)]
    session = read_json(session_file, {})
    pretest = session.get("pretest_result", {})
    questions = load_practice_bank()
    candidate_questions, weakness_tags = part5_candidates(questions, pretest)
    part5_catalog = [
        {key: q[key] for key in (
            "id", "category", "question", "choices", "tags",
            "difficulty", "difficulty_label",
        )}
        for q in candidate_questions
    ]
    prompt = f"""GPTCoach型ATI診断として、次の学習者グラフと事前テスト結果を根拠に本人向けレポートを作る。
ATIの目的は適性と処遇の対応を提案すること。固定的な学習スタイルや人格診断は診断軸に使わない。
観測事実と推定を区別し、推定にはconfidenceとEvidenceLinkのrationaleを反映する。
構成は「事前テスト結果と誤答傾向」「目標と制約」「既有知識・概念別熟達度」「現在の動機づけ」「対話の能動性」
「適性―処遇の対応」「本人が選べる次の3ステップ」「未確認事項」。
事前テストは既有知識の客観的な観測結果として優先して扱う。ただし、20問だけから能力全般を断定しない。
誤答問題の問題文、選択肢、選んだ答え、正解から共通するつまずきを分析し、対話中の自己申告と区別して示す。
事前テストのreflection_answerは、誤答理由についての本人の説明である。正誤データと組み合わせて弱点と処遇を考えるが、本人の説明だけで断定しない。
低動機なら支持を優先し、初学者には明示的支援、熟達者には支援を減らす。
学習制約が強い場合は、難易度ではなく実行量・頻度・期限を現実的に調整する。

レポート本文には問題・クイズ・課題を作成しない。練習問題はプログラムが末尾にだけ追加する。
事前テストから抽出した弱点タグは {json.dumps(weakness_tags, ensure_ascii=False)}。
誤答傾向と対話診断に合うPart 5の問題IDを、重複なしで10件選ぶ。
誤答と同じ文法・語彙上のつまずきを練習できる問題を優先する。
事前テストの範囲・難易度別結果も参照し、既有知識に合う難易度を選ぶ。
Part 5: {json.dumps(part5_catalog, ensure_ascii=False)}

JSONで {{"report":"Markdown本文","next_questions":["確認質問"],
"recommended_strategy":"次回の支援方針","strategy_rationale":"根拠",
"selected_part5_ids":["10件"],"practice_reason":"選択理由"}} のみ返す。
事前テスト結果: {json.dumps(pretest, ensure_ascii=False)}
グラフ: {json.dumps(relevant, ensure_ascii=False)}"""
    print(f"{len(relevant)}件の根拠データからレポートを生成しています（最大約60秒）...")
    try:
        result = gemini_json(prompt)
    except KeyboardInterrupt:
        print("\nレポート生成を中断しました。データは失われていません。")
        return
    except (RuntimeError, json.JSONDecodeError) as exc:
        print(f"\nレポートを生成できませんでした: {exc}")
        return
    if not isinstance(result, dict) or not isinstance(result.get("report"), str):
        print("\nレポートを生成できませんでした: Geminiの応答形式が想定と異なります。")
        return
    selected, metadata = select_practice(
        result, questions, [question["id"] for question in candidate_questions]
    )
    practice = build_practice_section(selected, str(result.get("practice_reason", "")))
    full_report = result["report"].rstrip() + "\n\n" + practice
    print(full_report)
    session["report"] = full_report
    session["next_questions"] = result.get("next_questions", [])
    session["recommended_strategy"] = result.get("recommended_strategy", "")
    session["strategy_rationale"] = result.get("strategy_rationale", "")
    session["selected_problem_ids"] = [q["id"] for q in selected]
    session["selected_practice_groups"] = metadata
    write_json(session_file, session)


if __name__ == "__main__":
    main()
