"""GPTCoach型の状態推定・戦略選択・応答生成による学習対話。"""

from __future__ import annotations

import json
from typing import Callable

from coaching_config import (
    ATI_APTITUDE_AXES,
    ATI_TREATMENTS,
    CONTEXT_FACTORS,
    MAX_BODY_TURNS,
    MIN_BODY_TURNS,
    OPENING_TURNS,
    TREATMENT_RULES,
)
from learner_graph import (
    GRAPH_FILE,
    SESSION_FILE,
    add_coaching_decision,
    add_utterance,
    gemini_json,
    new_graph,
    write_json,
)

PROFILE_FIELDS = {
    "domain": "学習分野",
    "goal": "なぜ、いつまでに、どのレベルまで学びたいか",
    "prior_experience": "経験期間と既習内容",
    "known_topics": "自力でできること",
    "stumbling_blocks": "具体的につまずいた経験",
    "deadline": "期限（未定でもよい）",
    "time_per_session": "1回に使える時間",
    "frequency_per_week": "週あたりの学習回数",
    "resources": "利用できる教材・デバイス・支援者",
}
REQUIRED_PROFILE_FIELDS = {"domain", "goal", "prior_experience", "stumbling_blocks"}
EXERCISE_PHRASES = (
    "解いてください", "解いてみて", "正解を選", "選択肢から",
    "穴埋め", "クイズ", "練習問題", "例題", "次の英文", "次の問題",
)
CONFIRMATION_PHRASES = (
    "という理解で合っていますか", "という理解であっていますか",
    "という認識で合っていますか", "という認識であっていますか",
    "ということで合っていますか", "ということであっていますか",
)


def enforce_diagnostic_only(
    turn: dict,
    fallback_question: str,
    allow_summary_confirmation: bool = False,
) -> dict:
    """対話中に演習問題が混入した場合、診断質問へ置き換える。"""
    message = str(turn.get("message", ""))
    question = str(turn.get("question", ""))
    if any(phrase in f"{message}\n{question}" for phrase in EXERCISE_PHRASES):
        cleaned = dict(turn)
        cleaned["message"] = "ありがとうございます。学習状況をもう少し確認します。"
        cleaned["question"] = fallback_question
        cleaned["complete"] = False
        cleaned["reason"] = "対話中の問題演習を避け、診断情報だけを確認するため"
        return cleaned
    if (not allow_summary_confirmation
            and any(phrase in question for phrase in CONFIRMATION_PHRASES)):
        cleaned = dict(turn)
        cleaned["question"] = fallback_question
        cleaned["complete"] = False
        cleaned["reason"] = "途中で逐次確認せず、Closingでまとめて確認するため"
        return cleaned
    return turn


def read_answer(prompt_text: str) -> str | None:
    """標準入力がない実行環境でも例外終了しないように回答を読む。"""
    try:
        return input(prompt_text).strip()
    except EOFError:
        print("\n入力を受け取れません。ターミナルで実行するか、gptcoach_app.pyを使用してください。")
        return None
    except KeyboardInterrupt:
        print("\n入力を中断しました。")
        return None


def llm_call(prompt: str, generator: Callable[[str], dict] = gemini_json) -> dict:
    result = generator(prompt)
    if not isinstance(result, dict):
        raise ValueError("LLMの応答がJSONオブジェクトではありません。")
    return result


def choose_profile_turn(profile: dict, history: list[dict], generator=gemini_json) -> dict:
    turn = llm_call(f"""あなたはGPTCoach型の支持的な学習コーチです。Openingフェーズで、
自然な会話を通じて目標・文脈・既有知識・制約を確認してください。
名前、氏名、ニックネーム、呼び名は質問しないでください。診断に必要な情報を優先してください。
項目: {json.dumps(PROFILE_FIELDS, ensure_ascii=False)}
必須項目: {json.dumps(sorted(REQUIRED_PROFILE_FIELDS), ensure_ascii=False)}
確定済み: {json.dumps(profile, ensure_ascii=False)}
履歴: {json.dumps(history, ensure_ascii=False)}
Openingは{OPENING_TURNS}問固定で、現在は{len(history) + 1}問目である。

JSONのみ:
{{"message":"共感的な短い応答","question":"一度に1つの質問","target_field":"項目名",
"profile_updates":{{}},"complete":false}}
履歴から確実に分かる値をprofile_updatesへ入れる。既に分かる内容は聞き直さない。
このフェーズは診断情報の収集だけを行う。問題、クイズ、例題、練習課題を提示せず、
学習者にその場で問題を解くよう求めない。演習は最終レポートでのみ提示する。
質問数を増減させず、{OPENING_TURNS}問の中で未確認情報を優先する。
最後の回答を読み取った後は、履歴から分かる項目をprofile_updatesへ可能な範囲で反映する。""", generator)
    turn = enforce_diagnostic_only(
        turn, "これまでの学習経験と、難しいと感じている点を言葉で教えてください。"
    )
    question = str(turn.get("question", ""))
    if (turn.get("target_field") == "name"
            or any(word in question for word in ("名前", "ニックネーム", "呼び名"))):
        target = next(
            (key for key in ("goal", "prior_experience", "stumbling_blocks",
                             "time_per_session", "frequency_per_week")
             if key not in profile),
            "stumbling_blocks",
        )
        turn["target_field"] = target
        turn["question"] = {
            "goal": "TOEIC Part 5の学習で、いつまでに何ができるようになりたいですか？",
            "prior_experience": "これまでのTOEIC学習期間と、学習済みの内容を教えてください。",
            "stumbling_blocks": "Part 5で特に難しいと感じる内容や場面を教えてください。",
            "time_per_session": "1回の学習に使える時間はどのくらいですか？",
            "frequency_per_week": "1週間に何回程度なら学習できそうですか？",
        }[target]
    return turn


def collect_profile(generator=gemini_json) -> tuple[dict, list[dict]] | None:
    profile: dict = {}
    history: list[dict] = []
    print("=== GPTCoach型 ATI診断 ===")
    print("AI: これから目標や現在の状況を伺い、あなたに合う進め方を一緒に考えます。")
    print("終了する場合は「終了」と入力してください。\n")
    for _ in range(OPENING_TURNS):
        try:
            turn = choose_profile_turn(profile, history, generator)
        except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
            print(f"プロフィール対話を生成できませんでした: {exc}")
            return None
        updates = turn.get("profile_updates", {})
        if isinstance(updates, dict):
            for key, value in updates.items():
                if key in PROFILE_FIELDS and value not in (None, ""):
                    profile[key] = value
        message = str(turn.get("message", "")).strip()
        if message:
            print(f"AI: {message}")
        field = turn.get("target_field")
        if field not in PROFILE_FIELDS:
            field = next((key for key in PROFILE_FIELDS if key not in profile), "domain")
        question = str(turn.get("question") or f"{PROFILE_FIELDS[field]}を教えてください。")
        answer = read_answer(f"AI: {question}\nあなた: ")
        if answer is None:
            return None
        if answer == "終了":
            return None
        if answer:
            history.append({"question": question, "answer": answer, "target_field": field})
    for key in PROFILE_FIELDS:
        profile.setdefault(key, "未確認")
    return profile, history


def estimate_state(profile: dict, dialogue: list[dict], generator=gemini_json,
                   pretest: dict | None = None) -> dict:
    """GPTCoachの状態分類器に相当。ターンごとに内部状態を更新する。"""
    return llm_call(f"""あなたはGPTCoach型ATI診断の適性推定器です。
目的は、学習者がどの処遇に反応しやすいかを判断することです。
プロフィール: {json.dumps(profile, ensure_ascii=False)}
対話履歴: {json.dumps(dialogue, ensure_ascii=False)}
事前テスト結果: {json.dumps(pretest or {}, ensure_ascii=False)}
ATI適性軸: {json.dumps(ATI_APTITUDE_AXES, ensure_ascii=False)}
実行可能性を調整する文脈情報（適性ではない）: {json.dumps(CONTEXT_FACTORS, ensure_ascii=False)}

発話および事前テストに明示された証拠だけで保守的に推定し、JSONのみ返す:
{{"states":{{
"PRIOR_KNOWLEDGE":{{"value":"初学|基礎|中級|熟達|不明","confidence":0.0,"evidence":""}},
"MOTIVATION":{{"value":"低|揺れ|中|高|不明","change_talk":"低|中|高","commitment":"低|中|高","confidence":0.0,"evidence":""}},
"DIALOGUE_AGENCY":{{"value":"受動的|混合|能動的|不明","confidence":0.0,"evidence":""}}
}},"context":{{"CONSTRAINTS":{{"value":"余裕あり|制約あり|強い制約|不明",
"confidence":0.0,"evidence":""}}}},
"coverage":{{"PRIOR_KNOWLEDGE":0.0,"MOTIVATION":0.0,"DIALOGUE_AGENCY":0.0}},
"uncertain_inference":"本人に確認すべき推定1つ"}}
根拠がない状態を性格として断定しない。""", generator)


def select_strategy(state: dict, generator=gemini_json) -> dict:
    """GPTCoachの戦略選択器に相当。推定状態から処遇を選ぶ。"""
    return llm_call(f"""あなたはATI診断の処遇選択器です。
適性推定: {json.dumps(state, ensure_ascii=False)}
処遇候補: {json.dumps(ATI_TREATMENTS, ensure_ascii=False)}
適性―処遇の対応規則: {json.dumps(TREATMENT_RULES, ensure_ascii=False)}
JSONのみ返す:
{{"strategy":"戦略ID","rationale":"状態のどの根拠に基づくか",
"target_axis":"PRIOR_KNOWLEDGE|MOTIVATION|DIALOGUE_AGENCY|CONSTRAINTS",
"verify_inference":true}}
低動機なら支持またはchange talk喚起、初学者には明示的支援、熟達者には支援を減らす。
制約が強ければ実行量を調整する。確信度が低い重要推定はVERIFY_INFERENCEを優先する。""", generator)


AXIS_QUESTION_LIMITS = {
    "PRIOR_KNOWLEDGE": 3,
    "MOTIVATION": 2,
    "DIALOGUE_AGENCY": 2,
    "CONSTRAINTS": 1,
}


def rebalance_strategy(state: dict, strategy: dict, dialogue: list[dict]) -> dict:
    """同じ軸の確認を繰り返さず、未確認の診断軸へ質問を振り替える。"""
    counts = {
        axis: sum(item.get("target_axis") == axis for item in dialogue)
        for axis in AXIS_QUESTION_LIMITS
    }
    target = str(strategy.get("target_axis", "PRIOR_KNOWLEDGE"))
    if counts.get(target, 0) < AXIS_QUESTION_LIMITS.get(target, 1):
        return strategy
    coverage = state.get("coverage", {}) if isinstance(state, dict) else {}
    core_axes = ("PRIOR_KNOWLEDGE", "MOTIVATION", "DIALOGUE_AGENCY")
    available = [
        axis for axis in core_axes
        if counts[axis] < AXIS_QUESTION_LIMITS[axis]
    ]
    if not available:
        return strategy
    next_axis = min(available, key=lambda axis: (float(coverage.get(axis, 0.0)), counts[axis]))
    adjusted = dict(strategy)
    adjusted["target_axis"] = next_axis
    adjusted["strategy"] = "VERIFY_INFERENCE"
    adjusted["rationale"] = f"{target}の確認上限に達したため、未確認の{next_axis}を優先する"
    adjusted["verify_inference"] = True
    return adjusted


def diagnosis_complete(state: dict, completed_turns: int) -> bool:
    """最低ターン後、3つの中核適性が十分に確認できたら早期終了する。"""
    if completed_turns < MIN_BODY_TURNS:
        return False
    coverage = state.get("coverage", {}) if isinstance(state, dict) else {}
    axes = ("PRIOR_KNOWLEDGE", "MOTIVATION", "DIALOGUE_AGENCY")
    try:
        return all(float(coverage.get(axis, 0.0)) >= 0.7 for axis in axes)
    except (TypeError, ValueError):
        return False


def generate_turn(profile: dict, dialogue: list[dict], state: dict, strategy: dict,
                  turn_number: int, generator=gemini_json,
                  pretest: dict | None = None) -> dict:
    """GPTCoachの応答生成器に相当。選ばれた戦略を忠実に実行する。"""
    turn = llm_call(f"""あなたは支持的な学習コーチです。
プロフィール: {json.dumps(profile, ensure_ascii=False)}
対話履歴: {json.dumps(dialogue, ensure_ascii=False)}
状態推定: {json.dumps(state, ensure_ascii=False)}
今回の戦略: {json.dumps(strategy, ensure_ascii=False)}
事前テスト結果: {json.dumps(pretest or {}, ensure_ascii=False)}
現在のBodyターン: {turn_number}
Bodyは{MAX_BODY_TURNS}問固定であり、途中終了を判定せず、未確認または根拠の弱い適性を優先する。
JSONのみ返す:
{{"message":"共感・承認を含む短い応答","question":"次の質問を1つ",
"reason":"質問によってモデルの何が明確になるか"}}
戦略に従い、推定を断定しない。
質問は一度に1つ、100字以内。既に答えたことは聞かない。
Bodyでは「次に何をするか」「何問解くか」「どの教材を使うか」などの行動計画を繰り返し確認しない。
行動計画の最終確認はClosingの1回だけにする。時間・頻度・期限がプロフィールにあれば聞き直さない。
同じ内容を言い換えただけの「～という理解で合っていますか」を連続して出さない。
事前テストの誤答理由は必須質問ではない。既有知識の推定に追加情報が必要で、
知識不足・読み違い・時間不足などを区別する診断価値が高い場合だけ尋ねる。
対話中は診断情報の収集だけを行う。知識確認のためであっても、問題、クイズ、穴埋め、
例題、英文の正誤判定、練習課題を提示して解答を求めない。「この問題を解いてください」
という提案もしない。演習問題は対話完了後の最終レポートでのみ提示する。""", generator)
    return enforce_diagnostic_only(
        turn, "最近の学習で、難しいと感じた内容とその理由を教えてください。"
    )


def save_progress(graph: dict, profile: dict, dialogue: list[dict], state: dict | None) -> None:
    write_json(GRAPH_FILE, graph)
    write_json(SESSION_FILE, {
        "profile": profile,
        "dialogue": dialogue,
        "latest_state": state or {},
        "report": None,
        "learner_graph_file": GRAPH_FILE.name,
    })


def parse_frequency(value: object) -> int:
    digits = "".join(character for character in str(value) if character.isdigit())
    return int(digits) if digits else 0


def main() -> None:
    collected = collect_profile()
    if collected is None:
        print("対話を終了しました。")
        return
    profile, opening_history = collected
    profile.setdefault("name", "学習者")
    deadline = "" if profile["deadline"] in {"未定", "未確認", "分からない"} else str(profile["deadline"])
    graph = new_graph(str(profile.get("name", "学習者")), str(profile["domain"]), str(profile["goal"]),
                      deadline, str(profile["time_per_session"]),
                      parse_frequency(profile["frequency_per_week"]))
    for item in opening_history:
        add_utterance(graph, item["question"], item["answer"], "Opening",
                      f"PROFILE_{item['target_field'].upper()}")

    dialogue: list[dict] = []
    latest_state: dict | None = None
    save_progress(graph, profile, dialogue, latest_state)
    print("\nAI: ありがとうございます。ここから、現在の適性に合う支援方法を一緒に探します。")

    for number in range(1, MAX_BODY_TURNS + 1):
        try:
            latest_state = estimate_state(profile, dialogue)
            strategy = select_strategy(latest_state)
            strategy = rebalance_strategy(latest_state, strategy, dialogue)
            turn = generate_turn(profile, dialogue, latest_state, strategy, number)
        except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
            print(f"対話を生成できませんでした: {exc}")
            save_progress(graph, profile, dialogue, latest_state)
            return
        message = str(turn.get("message", "")).strip()
        if message:
            print(f"\nAI: {message}")
        question = str(turn.get("question") or "最近つまずいた場面を具体的に教えてください。").strip()
        answer = read_answer(f"AI: {question}\nあなた: ")
        if answer is None:
            break
        if answer == "終了":
            break
        if not answer:
            continue
        axis = str(strategy.get("target_axis", "PRIOR_KNOWLEDGE"))
        utterance_id = add_utterance(graph, question, answer, "Body", axis)
        add_coaching_decision(graph, utterance_id, str(strategy.get("strategy", "VERIFY_INFERENCE")),
                              str(strategy.get("rationale", "")), latest_state)
        dialogue.append({"question": question, "answer": answer, "target_axis": axis,
                         "strategy": strategy.get("strategy"), "utterance_id": utterance_id})
        save_progress(graph, profile, dialogue, latest_state)

    try:
        # 最後の回答を含めて状態を更新してからClosingへ進む。
        latest_state = estimate_state(profile, dialogue)
        closing = llm_call(f"""学習コーチとしてClosingを行う。
プロフィール:{json.dumps(profile, ensure_ascii=False)}
対話:{json.dumps(dialogue, ensure_ascii=False)}
最新状態:{json.dumps(latest_state, ensure_ascii=False)}
対話中に問題、クイズ、例題、練習課題を提示しない。演習は最終レポートでのみ提示する。
JSONのみ: {{"message":"断定を避けた短い振り返り","question":"本人が選ぶ次の一歩を1つ確認する質問"}}""")
        closing = enforce_diagnostic_only(
            closing, "今回の診断を踏まえて、次に取り組みたいことを教えてください。"
        )
        print(f"\nAI: {closing.get('message', '')}")
        answer = read_answer(
            f"AI: {closing.get('question', '次に試す小さな一歩は何にしますか？')}\nあなた: "
        )
        if answer and answer != "終了":
            utterance_id = add_utterance(graph, str(closing.get("question", "次の一歩")),
                                         answer, "Closing", "ACTION_COMMITMENT")
            dialogue.append({"question": closing.get("question", "次の一歩"), "answer": answer,
                             "target_axis": "ACTION_COMMITMENT", "utterance_id": utterance_id})
    except (RuntimeError, ValueError, json.JSONDecodeError):
        pass
    save_progress(graph, profile, dialogue, latest_state)
    print(f"\n対話を {GRAPH_FILE.name} に保存しました。")


if __name__ == "__main__":
    main()
