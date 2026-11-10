"""許諾済みScordia模試HTMLから問題データを抽出する。"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path


DATA_DIR = Path(__file__).resolve().parent / "question_data"
MOCK_CONFIGS = {
    1: "事前テスト用",
    2: "事後テストA用",
    3: "事後テストB用",
}


class Node:
    def __init__(self, tag="root", attrs=None, parent=None):
        self.tag = tag
        self.attrs = dict(attrs or [])
        self.parent = parent
        self.children = []

    def text(self):
        values = []
        for child in self.children:
            values.append(child.text() if isinstance(child, Node) else child)
        return " ".join(" ".join(values).split())

    def descendants(self, tag=None):
        for child in self.children:
            if isinstance(child, Node):
                if tag is None or child.tag == tag:
                    yield child
                yield from child.descendants(tag)

    def contains(self, target):
        return self is target or any(
            isinstance(child, Node) and child.contains(target) for child in self.children
        )


class TreeParser(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node()
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                self.stack = self.stack[:index]
                break

    def handle_data(self, data):
        if data.strip():
            self.stack[-1].children.append(data.strip())


def direct_nodes(node, tag):
    return [child for child in node.children if isinstance(child, Node) and child.tag == tag]


def passage_for(article):
    container = article.parent.parent
    parts = []
    for child in container.children:
        if not isinstance(child, Node) or child.contains(article):
            continue
        value = child.text()
        if value:
            parts.append(value)
    return "\n\n".join(parts)


def extract(mock_number: int):
    purpose = MOCK_CONFIGS[mock_number]
    source_url = f"https://scordia.net/mock-test/{mock_number}"
    source_file = DATA_DIR / "source_html" / f"scordia_mock_test_{mock_number}.html"
    output_file = DATA_DIR / f"scordia_mock_test_{mock_number}.json"
    parser = TreeParser()
    parser.feed(source_file.read_text(encoding="utf-8"))
    articles = list(parser.root.descendants("article"))
    if len(articles) != 66:
        raise ValueError(f"66問を想定しましたが、{len(articles)}問でした。")

    questions = []
    for number, article in enumerate(articles[:30], 1):
        paragraphs = direct_nodes(article, "p")
        choice_lists = direct_nodes(article, "ul")
        details_nodes = direct_nodes(article, "details")
        if not paragraphs or not choice_lists or not details_nodes:
            raise ValueError(f"第{number}問の構造を解析できません。")

        choices = [item.text() for item in direct_nodes(choice_lists[0], "li")]
        choices = [re.sub(r"^\(\s*[A-D]\s*\)\s*", "", choice) for choice in choices]
        details = details_nodes[0]
        details_text = details.text()
        correct_match = re.search(r"正解\s*([A-D])", details_text)
        if not correct_match:
            raise ValueError(f"第{number}問の正解を解析できません。")

        questions.append({
            "number": number,
            "part": "Part 5",
            "context_id": 0,
            "passage": "",
            "question": paragraphs[0].text(),
            "choices": choices,
            "answer": ord(correct_match.group(1)) - ord("A") + 1,
            "explanation": re.sub(r"^解答と解説を表示\s*", "", details_text),
        })

    payload = {
        "title": f"TOEIC 予想問題 第{mock_number}回（Part 5{purpose}）",
        "mock_number": mock_number,
        "assessment_use": purpose,
        "source_url": source_url,
        "source_name": "Scordia",
        "permission_note": "研究実験での利用許可を取得済み",
        "question_count": len(questions),
        "questions": questions,
    }
    output_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {len(questions)} questions to {output_file}")


if __name__ == "__main__":
    for number in MOCK_CONFIGS:
        extract(number)
