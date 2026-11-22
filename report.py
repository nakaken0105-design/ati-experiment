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


def generate_guided_explanations(
    lesson: str,
    selected: list[dict],
    adaptation_context: dict | None = None,
) -> dict[str, dict]:
    """教材本文の解法手順を、選択済み問題ごとの解説へ適用する。"""
    question_data = [
        {
            "id": question["id"],
            "question": question["question"],
            "choices": question["choices"],
            "answer": question["answer"],
            "original_explanation": question.get("explanation", ""),
            "category": question.get("category", ""),
            "tags": question.get("tags", []),
        }
        for question in selected
    ]
    adaptive_instruction = ""
    if adaptation_context:
        adaptive_instruction = f"""
これは適応的質問型の演習解説です。以下の適性・処遇情報を、各問題の解説方法へ明示的に反映してください。
適性・処遇情報:
{json.dumps(adaptation_context, ensure_ascii=False)}

必須の適応規則:
- PRIOR_KNOWLEDGEが初学・基礎なら、前提規則を補い、3～4段階の省略しない手順にする。
- PRIOR_KNOWLEDGEが中級・熟達なら、既知の説明を繰り返さず、短時間で見る箇所、例外、誤答の切り分けを示す。
- MOTIVATIONが低・揺れなら、1問ごとの達成可能な小目標と、最初に実行する1動作をsupport_noteに示す。
- MOTIVATIONが中・高なら、到達基準や進捗目標をsupport_noteに示す。
- DIALOGUE_AGENCYが受動的なら、順番を固定したチェックリスト型のstepsにする。
- DIALOGUE_AGENCYが能動的なら、根拠を自分の言葉で説明する問いをself_checkに示す。
- CONSTRAINTSが強ければ、短時間で優先して見る箇所をsupport_noteに示す。
根拠が不明な軸については推測で適応させないでください。同じ定型文を10問へ繰り返さず、問題内容に対応させてください。
"""
    prompt = f"""次のTOEIC Part 5教材で説明した解法を、10問の演習問題へ適用してください。
保存済みのanswerとoriginal_explanationを正しい根拠として扱い、正解を変更しないでください。
教材で説明していない別の解法を新たに中心にせず、教材内の用語と手順を使ってください。
{adaptive_instruction}

各問題について以下を作成してください。
- steps: どこを見て何を判断するかを、教材の解法順に2～4段階で示す
- key_point: 正解を決める最も重要な根拠を1～2文で示す
- common_trap: この問題で起こりやすい誤りを1文で示す
- support_note: 適性・処遇情報がある場合、その学習者向けの具体的な取り組み方を1～2文で示す。情報がなければ空文字
- self_check: 適性・処遇情報がある場合、解いた後の自己確認を1文で示す。情報がなければ空文字

教材本文:
{lesson}

問題データ:
{json.dumps(question_data, ensure_ascii=False)}

JSONのみ返してください:
{{"explanations":[{{"id":"問題ID","steps":["手順1","手順2"],
"key_point":"判断の決め手","common_trap":"注意点",
"support_note":"個別の進め方","self_check":"自己確認"}}]}}
"""
    try:
        result = gemini_json(prompt)
    except (RuntimeError, json.JSONDecodeError):
        return {}
    raw_items = result.get("explanations", []) if isinstance(result, dict) else []
    valid_ids = {str(question["id"]) for question in selected}
    explanations: dict[str, dict] = {}
    for item in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(item, dict):
            continue
        question_id = str(item.get("id", ""))
        if question_id not in valid_ids:
            continue
        steps = item.get("steps", [])
        explanations[question_id] = {
            "steps": [str(step).strip() for step in steps
                      if step is not None and str(step).strip()][:4]
            if isinstance(steps, list) else [],
            "key_point": str(item.get("key_point", "")).strip(),
            "common_trap": str(item.get("common_trap", "")).strip(),
            "support_note": str(item.get("support_note", "")).strip(),
            "self_check": str(item.get("self_check", "")).strip(),
        }
    return explanations


def build_practice_section(selected: list[dict], reason: str,
                           guided_explanations: dict[str, dict] | None = None) -> str:
    guided_explanations = guided_explanations or {}
    lines = [
        "## 練習問題",
        "",
        "上の要点と解法手順を使って、次の10問に取り組んでください。",
        "Scordiaの保存済み練習問題セットから、診断結果に応じてPart 5を10問選択しています。",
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
            "",
        ])
        guided = guided_explanations.get(str(question["id"]), {})
        steps = guided.get("steps", []) if isinstance(guided, dict) else []
        if steps:
            lines.extend(["#### この教材の解き方に沿った解説", ""])
            for step_number, step in enumerate(steps, 1):
                lines.append(f"{step_number}. {step}")
            key_point = str(guided.get("key_point", "")).strip()
            common_trap = str(guided.get("common_trap", "")).strip()
            support_note = str(guided.get("support_note", "")).strip()
            self_check = str(guided.get("self_check", "")).strip()
            if key_point:
                lines.extend(["", f"**判断の決め手：** {key_point}"])
            if common_trap:
                lines.extend(["", f"**注意する誤り：** {common_trap}"])
            if support_note:
                lines.extend(["", f"**あなた向けの進め方：** {support_note}"])
            if self_check:
                lines.extend(["", f"**解いた後の自己確認：** {self_check}"])
            lines.append("")
        lines.extend(["#### 保存済み問題の参考解説", "", question["explanation"], ""])
    lines.extend([
        "## 学習の完了チェック", "",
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
    prompt = f"""GPTCoach型ATI診断として、次の学習者グラフと事前テスト結果を根拠に、
本人がそのまま学習に使えるTOEIC Part 5の個別教材を作る。
ATIの目的は適性と処遇の対応を提案すること。固定的な学習スタイルや人格診断は診断軸に使わない。
観測事実と推定を区別し、推定にはconfidenceとEvidenceLinkのrationaleを反映する。
事前テストは既有知識の客観的な観測結果として優先して扱う。ただし、20問だけから能力全般を断定しない。
誤答問題の問題文、選択肢、選んだ答え、正解から共通するつまずきを分析し、対話中の自己申告と区別して示す。
事前テストのreflection_answerは、誤答理由についての本人の説明である。正誤データと組み合わせて弱点と処遇を考えるが、本人の説明だけで断定しない。

【適性を教材へ反映する必須規則】
1. 既有知識が少ない場合は、用語、基本規則、見分け方、解法手順を省略せず、明示的な説明と足場かけを多くする。
   既有知識が多い場合は、既知の基本説明を短縮し、例外、紛らわしい選択肢、時間短縮の判断へ重点を移す。
2. 動機づけが低い、迷いが強い場合は、達成可能な小目標、学ぶ理由、最初の一歩を示す。
   準備性が高い場合は、具体的な到達基準、実行順序、自己確認方法を示す。
3. 対話の能動性が低い場合は、チェックリストと順番の決まった解法を示す。
   能動性が高い場合は、説明を詰め込みすぎず、根拠の自己説明や複数の解き方の比較を促す。
4. 学習上の制約は難易度の診断と混同せず、教材の量、取り組む順序、復習頻度へ反映する。ただし、固定の制限時間や所要時間は設定しない。
この4規則のうち、グラフに根拠があるものを必ず本文の説明方法に反映する。推定値を羅列するだけで終えない。

【Markdown本文の構成】
## 1. 今回の学習目標
- 誤答傾向から優先分野を1～2個に絞り、学習後に何ができるようになるかを具体的に示す。

## 2. この分野の要点
- 教科書・参考書のように、用語、規則、文中での役割、見分ける根拠を説明する。
- 単なる学習方針ではなく、実際に問題を解くために必要な内容を書く。
- 説明の詳しさと支援量は上記の適性規則で調整する。

## 3. Part 5の解き方
- 対象分野に適した解法を番号付きで示す。
- どこを見るか、何を判断するか、選択肢をどう比較するか、文全体でどう確認するかを具体化する。
- よくある誤りと、迷ったときの判断基準も示す。

## 4. 解説付き例題
- 優先分野ごとに例題を1問、合計1～2問だけ作る。
- 問題、選択肢、正解、各手順でどこを見るか、誤答選択肢が不適切な理由まで直後に示す。
- これは理解用の例題であり、末尾の演習問題とは重複させない。

## 5. 学習の進め方
- 要点確認、例題、末尾の10問、誤答確認に取り組む順序を示す。固定の制限時間や所要時間は設定しない。
- 動機づけ、能動性、学習制約に応じた取り組み方を具体化する。

## 6. 学習後の確認
- 本人が確認できる到達基準を2～3個示す。
- 未確認事項がある場合だけ、断定を避けて簡潔に記す。

本文は日本語で、見出し、短い段落、番号付き手順、表を適宜用い、約800～1200字を目安にする。
「診断結果を説明するレポート」ではなく、「今すぐ学べる個別教材」を中心にする。

本文では上記の解説付き例題以外に、未解答の問題や課題を作成しない。
採点対象となる練習問題はプログラムが保存済み問題バンクから末尾に追加する。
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
    adaptation_context = {
        "profile_and_constraints": session.get("profile", {}),
        "latest_state": session.get("latest_state", {}),
        "coaching_decisions": [
            node for node in relevant
            if "lg:CoachingDecision" in (
                [node.get("@type")] if isinstance(node.get("@type"), str)
                else (node.get("@type") or [])
            )
        ][-5:],
        "recommended_strategy": result.get("recommended_strategy", ""),
        "strategy_rationale": result.get("strategy_rationale", ""),
    }
    guided_explanations = generate_guided_explanations(
        result["report"], selected, adaptation_context
    )
    practice = build_practice_section(
        selected,
        str(result.get("practice_reason", "")),
        guided_explanations,
    )
    full_report = result["report"].rstrip() + "\n\n" + practice
    print(full_report)
    session["report"] = full_report
    session["lesson_report"] = result["report"].rstrip()
    session["next_questions"] = result.get("next_questions", [])
    session["recommended_strategy"] = result.get("recommended_strategy", "")
    session["strategy_rationale"] = result.get("strategy_rationale", "")
    session["selected_problem_ids"] = [q["id"] for q in selected]
    session["practice_reason"] = str(result.get("practice_reason", ""))
    session["selected_practice_groups"] = metadata
    session["practice_guided_explanations"] = guided_explanations
    session["practice_adaptation_context"] = adaptation_context
    session["material_page"] = "lesson"
    session["practice_answers"] = {}
    session["practice_score"] = 0
    session["practice_submitted"] = False
    write_json(session_file, session)


if __name__ == "__main__":
    main()
