from html.parser import HTMLParser
from pathlib import Path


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
                return

    def handle_data(self, data):
        if data.strip():
            self.stack[-1].children.append(data.strip())


parser = TreeParser()
parser.feed((Path(__file__).resolve().parent / "question_data" / "source_html" / "scordia_mock_test_1.html").read_text(encoding="utf-8"))

for heading in parser.root.descendants():
    if heading.tag in {"h1", "h2", "h3"}:
        value = heading.text()
        if "解答" in value or "Part" in value or "第" in value:
            print(heading.tag, repr(value[:120]))

print("articles", sum(1 for _ in parser.root.descendants("article")))

articles = list(parser.root.descendants("article"))
for number in (0, 29, 30, 45, 46, 65):
    article = articles[number]
    print("ARTICLE", number + 1, article.text()[:300].encode("unicode_escape").decode())
    parent = article.parent
    for level in range(3):
        print(" PARENT", level, parent.tag, parent.attrs.get("class", ""), parent.text()[:180].encode("unicode_escape").decode())
        parent = parent.parent
