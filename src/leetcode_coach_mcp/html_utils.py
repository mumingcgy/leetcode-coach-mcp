from bs4 import BeautifulSoup
from markdownify import markdownify


def clean(html: str | None) -> str:
    doc = BeautifulSoup(html or "", "html.parser")
    for node in doc.select("script,style,iframe,noscript"):
        node.decompose()
    for node in doc.select("sup"):
        node.replace_with("^" + node.get_text())
    for node in doc.select("pre"):
        node.string = node.get_text()
    return (
        markdownify(str(doc), heading_style="ATX", bullets="-")
        .replace("\xa0", " ")
        .strip()
    )
