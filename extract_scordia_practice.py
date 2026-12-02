"""許諾済みScordia練習セットを最終レポート用問題バンクへ変換する。"""

import json
import re
from pathlib import Path

from extract_scordia_mock import TreeParser, direct_nodes

DATA_DIR = Path(__file__).resolve().parent / "question_data"
SOURCE_HTML_DIR = DATA_DIR / "source_html"
def set_config(category_id: str, category: str, number: int) -> dict:
    return {
        "set_id": f"{category_id}-{number}",
        "category": category,
        "part": "Part 5",
        "source_url": f"https://scordia.net/quiz/{category_id}/{number}",
        "file": SOURCE_HTML_DIR / f"scordia_{category_id}_{number}.html",
    }


SETS = [
    *[set_config("grammar", "文法", number) for number in range(1, 11)],
    *[set_config("vocabulary", "語彙", number) for number in range(1, 11)],
]
OUTPUT_FILE = DATA_DIR / "scordia_practice_bank.json"
PRETEST_POOL_FILE = DATA_DIR / "scordia_pretest_pool_301_400.json"
POSTTEST_POOL_FILE = DATA_DIR / "scordia_posttest_pool_401_500.json"
DIFFICULTY_LABELS = {1: "基礎", 2: "標準", 3: "応用"}
TEST_CATEGORY_TARGETS = {
    # 301～500問に共通して確保できる構成。各フォームは合計20問になる。
    "品詞・語形": {"基礎": 4, "標準": 0, "応用": 0},
    "動詞": {"基礎": 2, "標準": 2, "応用": 0},
    "準動詞・分詞": {"基礎": 2, "標準": 2, "応用": 0},
    "文の構造・機能語": {"基礎": 1, "標準": 2, "応用": 1},
    "語彙・語法": {"基礎": 1, "標準": 1, "応用": 2},
}


def grammar_ids(set_number: int, local_numbers: set[int]) -> set[str]:
    return {f"grammar-{set_number}-{number:03d}" for number in local_numbers}


# 実験用の文法100問は、選択肢と解説を確認して主要な測定対象を1つに固定する。
# 複数の文法事項を含む場合も、正答を決める中心的な知識で分類する。
EXPERIMENT_GRAMMAR_CATEGORIES = {
    "品詞・語形": (
        grammar_ids(7, {4})
        | grammar_ids(8, {2, 9, 12, 19})
        | grammar_ids(9, {1, 5, 8, 9, 16})
        | grammar_ids(10, {1, 3, 5, 8, 12, 19})
    ),
    "動詞": (
        grammar_ids(7, {2, 6, 8, 10, 14, 15, 17, 18, 22})
        | grammar_ids(8, {4, 7, 8, 24})
        | grammar_ids(9, {2, 4, 7, 14, 15, 21})
        | grammar_ids(10, {2, 11, 15, 25})
    ),
    "準動詞・分詞": (
        grammar_ids(7, {7, 12, 19})
        | grammar_ids(8, {3, 6, 16, 18, 20, 22})
        | grammar_ids(9, {3, 12, 18, 22, 23, 24})
        | grammar_ids(10, {16, 18, 24})
    ),
    "文の構造・機能語": (
        grammar_ids(7, {1, 3, 5, 9, 11, 13, 16, 20, 21, 23, 24, 25})
        | grammar_ids(8, {1, 5, 10, 11, 13, 14, 15, 17, 21, 23, 25})
        | grammar_ids(9, {6, 10, 11, 13, 17, 19, 20, 25})
        | grammar_ids(10, {4, 6, 7, 9, 10, 13, 14, 17, 20, 21, 22, 23})
    ),
}

TAG_RULES = {
    "前置詞": ("前置詞", "preposition"),
    "接続詞": ("接続詞", "conjunction"),
    "時制": ("時制", "現在完了", "過去完了", "未来完了"),
    "受動態": ("受動態", "受け身"),
    "品詞・語形": ("品詞", "語形", "形容詞", "副詞", "名詞形", "動詞形"),
    "不定詞・動名詞": ("不定詞", "動名詞", "to + 原形", "to不定詞"),
    "分詞": ("現在分詞", "過去分詞", "分詞構文"),
    "関係詞": ("関係代名詞", "関係副詞", "先行詞"),
    "仮定法・条件節": ("仮定法", "条件節", "if節"),
    "比較": ("比較級", "最上級", "比較表現"),
    "主語・動詞の一致": ("主語と動詞", "主語・動詞", "単数動詞", "複数動詞"),
    "代名詞・限定詞": ("代名詞", "所有格", "再帰代名詞", "限定詞", "冠詞"),
    "定型表現・語法": ("定型表現", "慣用表現", "語法", "コロケーション"),
    "人事": ("人事", "採用", "応募者", "従業員"),
    "財務・会計": ("財務", "会計", "予算", "請求書", "金融"),
    "法務・契約": ("法務", "契約", "規制", "合意書"),
    "IT": ("ソフトウェア", "システム", "情報技術"),
    "マーケティング": ("マーケティング", "広告", "販売促進"),
    "物流・貿易": ("物流", "貿易", "出荷", "配送", "在庫"),
}


def infer_tags(category: str, question: str, explanation: str) -> list[str]:
    # 詳細解説の誤答比較や例文まで使うと、正解テーマ以外の語も拾うため冒頭要約だけを見る。
    summary = re.split(r"詳しい解説|選択肢ごとの検討|覚え方のコツ", explanation, maxsplit=1)[0]
    text = f"{question} {summary}"
    tags = ["文法" if category == "文法" else "語彙"]
    for tag, keywords in TAG_RULES.items():
        if any(keyword.lower() in text.lower() for keyword in keywords):
            tags.append(tag)
    return list(dict.fromkeys(tags))


def infer_test_category(question_id: str, category: str, tags: list[str]) -> str:
    """学習前後で比較するため、Part 5問題を重複のない5分類へまとめる。"""
    if category == "語彙":
        return "語彙・語法"
    for test_category, question_ids in EXPERIMENT_GRAMMAR_CATEGORIES.items():
        if question_id in question_ids:
            return test_category
    tag_set = set(tags)
    if tag_set & {
        "関係詞", "前置詞", "接続詞", "代名詞・限定詞",
        "仮定法・条件節", "比較",
    }:
        return "文の構造・機能語"
    if tag_set & {"不定詞・動名詞", "分詞"}:
        return "準動詞・分詞"
    if "品詞・語形" in tag_set:
        return "品詞・語形"
    # 時制・態・一致・助動詞、および文法問題の残りを動詞領域として扱う。
    return "動詞"


def group_id_for(config: dict, number: int, passage: str, passage_ids: dict) -> str:
    return f"{config['set_id']}-{number:03d}"


def extract_set(config: dict) -> list[dict]:
    source_text = config["file"].read_text(encoding="utf-8")
    parser = TreeParser()
    parser.feed(source_text)
    articles = list(parser.root.descendants("article"))
    if not articles or len(articles) > 25:
        raise ValueError(f"{config['set_id']}の問題数が不正です: {len(articles)}問")
    # Next.jsの埋め込み問題データにあるScordia側の★1～★3を掲載順に取得する。
    difficulties = [
        int(value) for value in re.findall(r'difficulty\\":([123])', source_text)
    ]
    if len(difficulties) != len(articles):
        raise ValueError(
            f"{config['set_id']}の難易度を解析できません: "
            f"問題{len(articles)}問・難易度{len(difficulties)}件"
        )

    questions = []
    passage_ids = {}
    for number, article in enumerate(articles, 1):
        paragraphs = direct_nodes(article, "p")
        choice_lists = direct_nodes(article, "ul")
        details_nodes = direct_nodes(article, "details")
        if not paragraphs or not choice_lists or not details_nodes:
            raise ValueError(f"{config['set_id']} 第{number}問を解析できません。")
        choices = [item.text() for item in direct_nodes(choice_lists[0], "li")]
        choices = [re.sub(r"^\(\s*[A-D]\s*\)\s*", "", choice) for choice in choices]
        details_text = details_nodes[0].text()
        correct_match = re.search(r"正解\s*:?[\s　]*([A-D])", details_text)
        if not correct_match:
            raise ValueError(f"{config['set_id']} 第{number}問の正解を解析できません。")
        passage = ""
        explanation = re.sub(r"^解答と解説を表示\s*", "", details_text)
        question_id = f"{config['set_id']}-{number:03d}"
        tags = infer_tags(config["category"], paragraphs[0].text(), explanation)
        questions.append({
            "id": question_id,
            "set_id": config["set_id"],
            "set_number": number,
            "part": config["part"],
            "category": config["category"],
            "group_id": group_id_for(config, number, passage, passage_ids),
            "passage": passage,
            "source_url": config["source_url"],
            "question": paragraphs[0].text(),
            "choices": choices,
            "answer": ord(correct_match.group(1)) - ord("A") + 1,
            "explanation": explanation,
            "tags": tags,
            "test_category": infer_test_category(question_id, config["category"], tags),
            "difficulty": difficulties[number - 1],
            "difficulty_label": DIFFICULTY_LABELS[difficulties[number - 1]],
        })
    return questions


def main() -> None:
    by_set = {}
    for config in SETS:
        by_set[config["set_id"]] = extract_set(config)

    def collect(set_numbers: range, start_number: int) -> list[dict]:
        selected = []
        for category_id in ("grammar", "vocabulary"):
            for set_number in set_numbers:
                selected.extend(by_set[f"{category_id}-{set_number}"])
        for offset, question in enumerate(selected):
            question["global_number"] = start_number + offset
            question["number"] = start_number + offset
        return selected

    practice_questions = collect(range(1, 7), 1)
    pretest_questions = collect(range(7, 9), 301)
    posttest_questions = collect(range(9, 11), 401)

    def stratified_form(questions: list[dict], offset: int = 0, stride: int = 1) -> list[str]:
        selected_by_category: dict[str, list[str]] = {}
        for test_category, difficulty_targets in TEST_CATEGORY_TARGETS.items():
            category_ids = []
            for difficulty, count in difficulty_targets.items():
                if count == 0:
                    continue
                candidates = [
                    question for question in questions
                    if question["test_category"] == test_category
                    and question["difficulty_label"] == difficulty
                ]
                total_needed = count * stride
                if len(candidates) < total_needed:
                    raise ValueError(
                        f"{test_category}・{difficulty}は{total_needed}問必要ですが、"
                        f"{len(candidates)}問しかありません"
                    )
                # 各層の全範囲から等間隔で取り、α・βは偶数／奇数位置へ分ける。
                spread = [
                    candidates[int((index + 0.5) * len(candidates) / total_needed)]
                    for index in range(total_needed)
                ]
                chosen = spread[offset::stride]
                if len(chosen) != count:
                    raise ValueError(f"{test_category}・{difficulty}の選定に失敗しました")
                category_ids.extend(question["id"] for question in chosen)
            if len(category_ids) != 4:
                raise ValueError(f"{test_category}が4問になっていません")
            selected_by_category[test_category] = category_ids

        # 同一カテゴリーが4問連続しないよう、5分類を1問ずつ巡回して並べる。
        return [
            selected_by_category[test_category][round_index]
            for round_index in range(4)
            for test_category in TEST_CATEGORY_TARGETS
        ]

    pretest_forms = {"pretest": stratified_form(pretest_questions)}
    posttest_forms = {
        "alpha": stratified_form(posttest_questions, offset=0, stride=2),
        "beta": stratified_form(posttest_questions, offset=1, stride=2),
    }

    def payload(questions: list[dict], purpose: str, number_range: str,
                forms: dict[str, list[str]] | None = None) -> dict:
        used_set_ids = list(dict.fromkeys(question["set_id"] for question in questions))
        return {
            "source_name": "Scordia",
            "permission_note": "研究実験での利用許可を取得済み",
            "purpose": purpose,
            "number_range": number_range,
            "sets": [
                {key: str(value) if key == "file" else value for key, value in config.items()}
                for config in SETS if config["set_id"] in used_set_ids
            ],
            "question_count": len(questions),
            "form_design": {
                "version": "five-category-v1",
                "question_count": 20,
                "category_counts": {
                    test_category: 4 for test_category in TEST_CATEGORY_TARGETS
                },
                "difficulty_counts": {"基礎": 10, "標準": 7, "応用": 3},
                "category_difficulty_counts": TEST_CATEGORY_TARGETS,
            } if forms else None,
            "forms": forms or {},
            "questions": questions,
        }

    outputs = {
        OUTPUT_FILE: payload(practice_questions, "最終レポート用演習", "1-300"),
        PRETEST_POOL_FILE: payload(
            pretest_questions, "既有知識事前テスト候補", "301-400", pretest_forms
        ),
        POSTTEST_POOL_FILE: payload(
            posttest_questions, "学習事後テスト候補", "401-500", posttest_forms
        ),
    }
    for output_file, data in outputs.items():
        output_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {len(data['questions'])} questions to {output_file}")


if __name__ == "__main__":
    main()
