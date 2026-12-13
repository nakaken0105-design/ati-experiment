"""GPTCoach型ATI診断の適性、文脈情報、処遇候補と対応規則。"""

# 比較実験では両条件の回答する質問を15回にそろえ、その後に回答不要のまとめを表示する。
OPENING_TURNS = 4
MIN_BODY_TURNS = 11
MAX_BODY_TURNS = 11
CLOSING_TURNS = 1
TOTAL_DIALOGUE_TURNS = OPENING_TURNS + MAX_BODY_TURNS + CLOSING_TURNS

# ATIの中核適性。自己調整学習尺度と認知負荷は使用しない。
ATI_APTITUDE_AXES = {
    "PRIOR_KNOWLEDGE": {
        "label": "既有知識・熟達度",
        "priority": 1.0,
        "requirements": ["既習内容", "自力でできること", "具体的なつまずき"],
    },
    "MOTIVATION": {
        "label": "動機づけ・変化への構え",
        "priority": 1.0,
        "requirements": ["change talk", "sustain talk", "コミットメントの強さ"],
    },
    "DIALOGUE_AGENCY": {
        "label": "対話の能動性",
        "priority": 1.0,
        "requirements": ["自発的な探索", "質問生成", "直接解答への依存"],
    },
}

# 処遇の実行可能性を調整する情報であり、ATI適性には含めない。
CONTEXT_FACTORS = {
    "CONSTRAINTS": {
        "label": "学習環境・実行制約",
        "requirements": ["利用可能時間", "頻度", "教材・デバイス", "期限"],
    },
}

# 既存コードとの互換用。プロンプトでは適性と文脈を分けて扱う。
STATE_AXES = {**ATI_APTITUDE_AXES, **CONTEXT_FACTORS}

ATI_TREATMENTS = {
    "RAPPORT_SUPPORT": "共感と承認を優先し、変化を急がせない",
    "EVOKE_CHANGE_TALK": "本人の理由・希望・できそう感を引き出す",
    "COLLABORATIVE_PLANNING": "本人が選べる小さな行動計画を共同で作る",
    "SOCRATIC_SCAFFOLDING": "直接答えず、手がかりと問い返しで探索を支える",
    "DIRECT_INSTRUCTION": "既有知識が少ない場合に、短い説明と具体例を示す",
    "EXPERT_FADED_GUIDANCE": "既有知識が高い場合に支援を減らし、自己説明を促す",
    "CONSTRAINT_ADAPTATION": "利用可能時間・頻度・期限に合わせて実行量を調整する",
    "VERIFY_INFERENCE": "不確かな適性推定を本人に明示して確認する",
}

# 旧名称との互換用。
COACHING_STRATEGIES = ATI_TREATMENTS

TREATMENT_RULES = {
    "LOW_CONFIDENCE": {
        "condition": "中核適性のconfidenceが0.6未満",
        "preferred": ["VERIFY_INFERENCE"],
    },
    "PRIOR_KNOWLEDGE": {
        "初学": ["DIRECT_INSTRUCTION"],
        "基礎": ["DIRECT_INSTRUCTION", "SOCRATIC_SCAFFOLDING"],
        "中級": ["SOCRATIC_SCAFFOLDING", "EXPERT_FADED_GUIDANCE"],
        "熟達": ["EXPERT_FADED_GUIDANCE"],
    },
    "MOTIVATION": {
        "低": ["RAPPORT_SUPPORT"],
        "揺れ": ["EVOKE_CHANGE_TALK", "RAPPORT_SUPPORT"],
        "中": ["EVOKE_CHANGE_TALK", "COLLABORATIVE_PLANNING"],
        "高": ["COLLABORATIVE_PLANNING"],
    },
    "DIALOGUE_AGENCY": {
        "受動的": ["DIRECT_INSTRUCTION", "EVOKE_CHANGE_TALK"],
        "混合": ["SOCRATIC_SCAFFOLDING"],
        "能動的": ["SOCRATIC_SCAFFOLDING", "EXPERT_FADED_GUIDANCE"],
    },
    "CONSTRAINTS": {
        "制約あり": ["CONSTRAINT_ADAPTATION", "COLLABORATIVE_PLANNING"],
        "強い制約": ["CONSTRAINT_ADAPTATION"],
    },
}
