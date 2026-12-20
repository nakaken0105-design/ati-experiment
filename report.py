"""Closing: GPTCoach型ATIの適性・処遇履歴から根拠付きレポートを生成する。"""

import json
import re
from collections import Counter
from pathlib import Path

from learner_graph import GRAPH_FILE, SESSION_FILE, gemini_json, read_json, write_json
from openai_provider import openai_json
from extract_scordia_practice import infer_tags

PRACTICE_BANK_FILE = Path(__file__).with_name("question_data") / "scordia_practice_bank.json"
TOTAL_PROBLEM_COUNT = 10

LEARNING_STRATEGY_TREATMENT_INSTRUCTIONS = {
    "DETAILED_FEEDBACK": "理由、具体例、実行手順を省略せず、初めてでも実行できる説明量にする。",
    "GUIDED_FEEDBACK": "要点と手がかりを先に示し、自己確認できる問いや判断基準を添える。",
    "CONCISE_FEEDBACK": "既知の基礎説明を短縮し、判断理由、例外、自己説明を重視する。",
    "FOUNDATION_FIRST_SEQUENCE": "前提となる基礎を先に置き、迷わない固定順序で計画する。",
    "WEAKNESS_PRIORITY_SEQUENCE": "確認できた弱点と目標への寄与が大きい内容から計画する。",
    "LEARNER_CONTROLLED_SEQUENCE": "重点候補と選択基準を示し、本人が順序を変更できる計画にする。",
    "HIGH_SCAFFOLDING": "見本、細かな手順、確認基準、つまずいた場合の対応まで明示する。",
    "GUIDED_SCAFFOLDING": "部分的な手順と確認ポイントを示し、自力で決める範囲も残す。",
    "FADED_SCAFFOLDING": "不要な手がかりを減らし、自己判断、自己説明、弱点分析へ責任を移す。",
    "STEPWISE_PRESENTATION": "最初に短い全体像を示し、その後に実行内容を段階的に説明する。",
    "OVERVIEW_CHOICE_PRESENTATION": "全体像、選択肢、判断基準を中心に簡潔に示す。",
    "RAPPORT_SUPPORT": "負担を小さくした開始方法と、達成可能な小目標を含める。",
    "EVOKE_CHANGE_TALK": "本人が述べた目的や希望と、提案する学習行動を具体的に結び付ける。",
    "COLLABORATIVE_PLANNING": "調整可能な箇所と選択可能な代案を示す。",
    "SYSTEM_GUIDED_PLANNING": "判断負担を抑え、推奨案を明確に一つ示した上で変更可能にする。",
    "SHARED_CONTROL_PLANNING": "複数案を絞って示し、本人が選ぶ箇所を明確にする。",
    "LEARNER_LED_PLANNING": "本人の希望と提案を中心にし、システムは判断材料の補足に徹する。",
    "CONSTRAINT_ADAPTATION": "利用可能な時間、頻度、教材の範囲に確実に収める。",
    "VERIFY_INFERENCE": "不明な情報を断定せず、必要な部分は仮定として明記する。",
    "DIRECT_INSTRUCTION": "取り組む順番と具体的手順を明確にする。",
    "SOCRATIC_SCAFFOLDING": "自己確認や振り返りの問いを組み込む。",
    "EXPERT_FADED_GUIDANCE": "基礎説明を減らし、自律的な判断を重視する。",
}


def selected_treatment_instructions(record: dict) -> list[dict[str, str]]:
    """選択済みの処遇だけを、生成時に実行できる指示へ変換する。"""
    selected = record.get("selected_treatments", [])
    if not isinstance(selected, list):
        return []
    return [
        {
            "code": str(code),
            "instruction": LEARNING_STRATEGY_TREATMENT_INSTRUCTIONS[str(code)],
        }
        for code in selected
        if str(code) in LEARNING_STRATEGY_TREATMENT_INSTRUCTIONS
    ]


def generate_closing_summary(
    record: dict,
    generator=openai_json,
) -> list[str]:
    """対話終了時のClosingだけを生成する。

    この段階では詳細な学習提案を生成せず、利用者が方針の修正点を
    入力できる程度の短いまとめだけを返す。
    """
    dialogue = [
        {
            "phase": str(item.get("phase", "")),
            "question": str(item.get("question", "")),
            "answer": str(item.get("answer", "")),
        }
        for item in record.get("dialogue", [])
        if isinstance(item, dict)
    ]
    prompt = f"""あなたはTOEIC学習方略を設計する対話担当です。
15問の対話が終了したため、Closingとして方針案の短いまとめだけを作成してください。
この段階では、詳細な学習提案、期間別ロードマップ、週間表、学習手順は生成しないでください。

対話:
{json.dumps(dialogue, ensure_ascii=False)}

累積した学習者情報:
{json.dumps(record.get('latest_state', {}), ensure_ascii=False)}

内部で選択された支援方針と、その具体的な反映方法:
{json.dumps(selected_treatment_instructions(record), ensure_ascii=False)}

条件:
- 3～5文で、目標と期限、現在の状況、利用可能な学習量、優先する内容、進め方の大枠をまとめる。
- 利用者が修正の要否を判断できる具体性は持たせるが、詳細な学習提案にはしない。
- 対話で確認できていない事実を作らない。不明な情報は断定しない。
- ATI、適性、処遇、中核適性、内部状態、支援方針のコード名を書かない。
- 利用者への質問文や「変更点を入力してください」という案内は含めない。
- 各文を独立した配列要素にする。
- 上記の「内部で選択された支援方針」を方針案の説明量、優先順序、本人の選択範囲へ反映する。
- 支援方針のコード名は書かず、利用者が読める自然な表現へ変換する。

JSONのみ返してください。
{{"closing_summary":["まとめ1","まとめ2","まとめ3"]}}
"""
    result = generator(prompt)
    if not isinstance(result, dict):
        raise RuntimeError("Closingの応答形式が正しくありません。")
    raw_summary = result.get("closing_summary", [])
    summary = [
        str(item).strip() for item in raw_summary
        if item is not None and str(item).strip()
    ][:5] if isinstance(raw_summary, list) else []
    if not summary:
        raise RuntimeError("Closingが空でした。")
    return summary


def normalize_strategy_markdown(markdown: str) -> str:
    """手法Aの学習方略を、段落単位で読みやすいMarkdownに整える。"""
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[str] = []
    index = 0
    list_pattern = re.compile(r"^\s*(?:[-*+] |\d+[.)] )")

    while index < len(lines):
        line = lines[index].rstrip()
        stripped = line.strip()
        if not stripped:
            index += 1
            continue

        if stripped.startswith("|"):
            table = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                table.append(lines[index].strip())
                index += 1
            blocks.append("\n".join(table))
            continue

        if list_pattern.match(line):
            items = []
            while index < len(lines):
                candidate = lines[index].rstrip()
                if not candidate.strip():
                    index += 1
                    continue
                if not list_pattern.match(candidate):
                    break
                items.append(candidate.strip())
                index += 1
            blocks.append("\n".join(items))
            continue

        # 見出し、区切り線、文章はそれぞれ独立したブロックにする。
        blocks.append(stripped)
        index += 1

    return "\n\n".join(blocks).strip()


def generate_learning_strategy_report(
    record: dict,
    feedback: str = "",
    previous_report: str = "",
    generator=openai_json,
) -> dict:
    """手法Aの対話結果から、TOEIC全体の学習方略レポートを生成する。

    旧Part 5教材レポートとは分離し、問題や解説ではなく、目標期限までの
    学習方略、週間計画、進捗確認、修正基準をMarkdownで返す。
    """
    dialogue = [
        {
            "phase": str(item.get("phase", "")),
            "question": str(item.get("question", "")),
            "answer": str(item.get("answer", "")),
        }
        for item in record.get("dialogue", [])
        if isinstance(item, dict)
    ]
    closing_summary = record.get("closing_summary", [])
    if not isinstance(closing_summary, list):
        closing_summary = []
    revision = f"""
Closingで利用者に提示した方針案:
{json.dumps(closing_summary, ensure_ascii=False)}
"""
    if feedback:
        revision += f"""

Closingに対する利用者からの変更希望:
{feedback}

変更希望を具体的に反映し、変更していない部分との整合性も保ってください。
希望をそのまま採用すると目標や制約と矛盾する場合は、理由と実行可能な代案を示してください。
"""
    else:
        revision += "\n利用者はClosingの方針案について変更なしと回答しました。\n"
    if previous_report:
        # 旧形式の進行中セッションを完了できるように残す。
        revision += f"\n旧形式で先に提示済みの学習提案:\n{previous_report}\n"

    prompt = f"""あなたはTOEIC学習方略を設計する専門家です。
15問の対話と内部状態を根拠に、目標期限までの個別学習方略を作成してください。
対象はTOEIC Listening/Readingの全Partです。

対話:
{json.dumps(dialogue, ensure_ascii=False)}

累積した学習者情報:
{json.dumps(record.get('latest_state', {}), ensure_ascii=False)}

内部で選択された支援方針と、その具体的な反映方法:
{json.dumps(selected_treatment_instructions(record), ensure_ascii=False)}
{revision}

処遇反映の必須条件:
- 上記に列挙された選択済みの支援方針だけを、説明量、学習順序、足場かけ、提示方法、本人の選択範囲へ具体的に反映する。
- 選択されていない相反する方針を一律に混ぜず、平均的で誰にでも同じ提案にしない。
- 出力前に、選択済みの各支援方針が本文のどこかへ実質的に反映されているか内部で確認する。
- コード名や内部分類は本文へ書かず、自然な学習提案として表現する。

レポート条件:
- 目標、期限、現在水準、使える時間、弱点、継続上の制約を結び付ける。
- TOEIC全Partを均等に並べず、目標達成への寄与と本人の課題から優先順位を付ける。
- 期間別ロードマップと、頻度・1回の時間・学習内容が分かる週間計画を示す。
- 1回の学習手順、進捗の測定方法、計画を変更する条件を示す。
- 方略名や行動だけを指示するBlind trainingにせず、内部では次の4点を必ず具体化する。
  - What：何を学習するのか。優先するPart、技能、教材の種類を具体化する。
  - When：いつ、どの頻度・時間・期間で実行するのかを具体化する。
  - Why：なぜ本人にその方略が必要なのかを、対話で得た目標・課題・制約と結び付ける。
  - How：教材をどの順番で使い、1回の学習をどの手順で進めるのかを具体化する。
- Self-control trainingとして、実行後に何を記録し、どう評価し、どの条件で方略を修正するかを示す。
- 「頑張る」「復習する」「問題を解く」だけの曖昧な指示で終わらせない。
- 教材名を捏造しない。不明なら「公式問題集」「単語教材」など種類で示す。
- 問題、クイズ、例題、解答解説は作らない。
- スコア上昇を保証しない。
- ATI、適性、処遇、中核適性、内部状態、支援方針のコード名を本文に書かない。
- WWW&H、What、When、Why、Howという理論上の名称や英字ラベルは本文に書かない。
- 日本語のMarkdownで、本人がそのまま実行できる具体性を持たせる。
- 箇条書きを連続させず、現状、理由、方針はそれぞれ2～4文の短い文章で説明する。手順などは箇条書きでも構わない
- 項目の比較や予定は必要に応じてMarkdown表にまとめ、細かな箇条書きの羅列を避ける。
- 重要な結論を各節の最初に置き、同じ説明を別の節で繰り返さない。
- 各見出しの前後、文章の段落間、表や箇条書きの前後には必ず空行を1行入れる。
- 一つの段落を不必要に改行せず、意味のまとまりが変わるところで段落を分ける。

本文の見出し名、節数、順序は固定しません。対話内容と提案量に応じて、
利用者が読みやすく実行しやすい構成を選んでください。ただし、次の情報は本文中に含めてください。
- 目標・期限と現在の状況
- 方略を提案する理由と優先する学習内容
- 目標期限までの期間別の進め方と、現実的な週間計画
- 1回の学習を進める具体的な手順
- 記録する内容、進捗の判断基準、計画を修正する条件
- 今日または次の学習日に最初に行うこと
- 情報不足による仮定がある場合は、その事実

JSONのみ返してください。
{{"report":"読みやすく構成したMarkdown本文"}}
"""
    result = generator(prompt)
    if not isinstance(result, dict):
        raise RuntimeError("学習方略レポートの応答形式が正しくありません。")
    report = str(result.get("report", "")).strip()
    if not report:
        raise RuntimeError("学習方略レポートが空でした。")
    report = normalize_strategy_markdown(report)
    return {"closing_summary": closing_summary, "report": report}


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
