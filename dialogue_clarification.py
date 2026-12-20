"""対話中の確認質問を通常回答と分けて処理する共通機能。"""

from __future__ import annotations

import json
import re
from typing import Any, Callable


_QUESTION_LIKE = re.compile(
    r"[?？]|どういう意味|どう答え|何を答え|どのように答え|"
    r"具体的には|例えば|教えて(?:ください)?|"
    r"(?:よく|良く)?(?:分|わ)かりません|難しいです"
)


def clarification_response(
    current_question: str,
    user_input: str,
    generator: Callable[[str], Any],
) -> dict[str, str] | None:
    """説明要求なら応答を返し、通常の回答ならNoneを返す。

    「週5日でいいですか？」のように疑問形で回答する場合は通常回答として
    扱い、質問の意味・範囲・答え方を尋ねている場合だけ確認質問に分類する。
    """
    text = user_input.strip()
    if not text or not _QUESTION_LIKE.search(text):
        return None

    prompt = f"""あなたは学習支援対話の入力判定担当です。
現在の質問に対する利用者入力が、回答ではなく「質問の意味・範囲・答え方・具体例を尋ねる確認質問」か判定してください。

現在の質問:
{current_question}

利用者入力:
{text}

判定規則:
- 入力の主目的が、質問の意味、対象範囲、答え方、具体例の確認ならis_clarificationをtrueにする。
- 「週5日でいいですか」「これならできますか」のように、疑問形でも利用者自身の状況や希望を回答しているならfalseにする。
- 回答として利用できる具体的な情報を含む場合は、原則falseにする。
- trueの場合、利用者の疑問へ短く答え、元の質問を分かりやすい一問に言い換える。
- 学習者の状況を推測して補わない。

次のJSONだけを返してください。
{{
  "is_clarification": true,
  "reply": "確認質問への短い説明",
  "rephrased_question": "分かりやすく言い換えた元の質問"
}}
"""
    try:
        result = generator(prompt)
    except Exception:
        # 確認質問を誤って回答として記録するより、元の質問を維持する。
        return {
            "reply": "この質問では、正解ではなく、現在の状況や普段のやり方を教えてください。",
            "rephrased_question": current_question,
        }

    if not isinstance(result, dict):
        return None
    value = result.get("is_clarification", False)
    is_clarification = value is True or str(value).strip().lower() == "true"
    if not is_clarification:
        return None

    reply = str(result.get("reply", "")).strip()
    rephrased = str(result.get("rephrased_question", "")).strip()
    if not reply:
        reply = "質問の意図を説明します。"
    if not rephrased:
        rephrased = current_question
    return {"reply": reply, "rephrased_question": rephrased}

