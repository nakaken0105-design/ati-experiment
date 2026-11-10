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
TEST_FORM_TARGETS = {
    ("文法", "基礎"): 4,
    ("文法", "標準"): 4,
    ("文法", "応用"): 2,
    ("語彙", "基礎"): 4,
    ("語彙", "標準"): 4,
    ("語彙", "応用"): 2,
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
        questions.append({
            "id": f"{config['set_id']}-{number:03d}",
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
            "tags": infer_tags(config["category"], paragraphs[0].text(), explanation),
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
        selected = []
        for (category, difficulty), count in TEST_FORM_TARGETS.items():
            candidates = [
                question for question in questions
                if question["category"] == category
                and question["difficulty_label"] == difficulty
            ]
            # 候補の先頭だけに偏らないよう、該当層の全範囲から等間隔で抽出する。
            total_needed = count * stride
            spread = [
                candidates[int((index + 0.5) * len(candidates) / total_needed)]
                for index in range(total_needed)
            ]
            chosen = spread[offset::stride]
            if len(chosen) != count:
                raise ValueError(f"{category}・{difficulty}の問題数が不足しています")
            selected.extend(question["id"] for question in chosen)
        return selected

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
                "question_count": 20,
                "category_counts": {"文法": 10, "語彙": 10},
                "difficulty_counts_per_category": {"基礎": 4, "標準": 4, "応用": 2},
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
