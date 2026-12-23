"""手法評価アンケートで共通利用する質問項目。"""

ITEMS = (
    ("state_fit", "質問は、自分の学習状況に合っていた"),
    ("understanding", "システムは、自分の学習上の特徴を理解していた"),
    ("personalization", "自分に合わせた支援だと感じた"),
    ("usefulness", "提示された学習提案は役に立つと感じた"),
    (
        "strategy_feasibility",
        "提示された学習方略は、自分でも実行できそうだと感じた",
    ),
    ("naturalness", "対話は自然であった"),
    ("answerability", "質問には回答しやすかった"),
    ("explanation_clarity", "学習内容の説明は理解しやすかった"),
    (
        "metacognitive_awareness",
        "対話を通して、自分の苦手な点や理解不足に気づくことができた",
    ),
    ("learning_motivation", "この支援によって今後も学習を続けたいと思った"),
    (
        "consistency_trust",
        "対話と学習提案の内容に矛盾がなく、信頼できると感じた",
    ),
    ("satisfaction", "今後もこのシステムを利用したいと思った"),
)

SCALE = tuple(range(1, 8))

