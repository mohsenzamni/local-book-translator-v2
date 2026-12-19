"""Fetch public HTML pages and extract their readable article content."""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests

from book_translator.config import REQUEST_TIMEOUT_SECONDS

_MAX_PAGE_BYTES = 5 * 1024 * 1024
_MAX_REDIRECTS = 5
_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
_IGNORED_TAGS = {
    "aside", "button", "footer", "form", "iframe", "nav", "noscript",
    "script", "style", "svg",
}
_BLOCK_TAGS = {
    "article", "blockquote", "div", "figcaption", "figure", "h1", "h2",
    "h3", "h4", "h5", "h6", "header", "li", "main", "ol", "p", "pre",
    "section", "table", "tbody", "td", "th", "thead", "tr", "ul",
}


@dataclass
class _Element:
    tag: str
    attrs: dict[str, str]
    children: list[_Element | str] = field(default_factory=list)


class _DocumentParser(HTMLParser):
    """Build a small tolerant tree used to select and render article content."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Element("document", {})
        self.stack = [self.root]

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        element = _Element(tag, {key: value or "" for key, value in attrs})
        self.stack[-1].children.append(element)
        if tag not in _VOID_TAGS:
            self.stack.append(element)

    def handle_startendtag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        self.stack[-1].children.append(
            _Element(tag, {key: value or "" for key, value in attrs})
        )

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if data:
            self.stack[-1].children.append(data)


def _elements(node: _Element):
    for child in node.children:
        if isinstance(child, _Element):
            yield child
            yield from _elements(child)


def _plain_text(node: _Element) -> str:
    pieces: list[str] = []

    def visit(element: _Element) -> None:
        if element.tag in _IGNORED_TAGS:
            return
        for child in element.children:
            if isinstance(child, _Element):
                visit(child)
            else:
                pieces.append(child)

    visit(node)
    return " ".join(" ".join(pieces).split())


def _render(element: _Element) -> str:
    tag = element.tag
    if tag in _IGNORED_TAGS:
        return ""
    if tag == "br":
        return "\n"
    if tag == "img":
        alt = element.attrs.get("alt", "").strip()
        return f"[{alt}]" if alt else ""

    if tag == "pre":
        code = _plain_text(element).strip()
        return f"\n```\n{code}\n```\n" if code else ""

    if tag in {"ul", "ol"}:
        items = []
        number = 1
        for child in element.children:
            if isinstance(child, _Element) and child.tag == "li":
                content = _render(child).strip()
                if content:
                    prefix = f"{number}. " if tag == "ol" else "- "
                    items.append(prefix + content)
                    number += 1
        return "\n" + "\n".join(items) + "\n" if items else ""

    if tag == "a":
        text = "".join(
            _render(child) if isinstance(child, _Element) else child
            for child in element.children
        ).strip()
        href = element.attrs.get("href", "").strip()
        if text and href.startswith(("http://", "https://")):
            return f"[{text}]({href})"
        return text

    raw_content = "".join(
        _render(child) if isinstance(child, _Element) else child
        for child in element.children
    )
    content = re.sub(r"[ \t\r\n]+", " ", raw_content).strip()

    if re.fullmatch(r"h[1-6]", tag):
        return f"\n{'#' * int(tag[1])} {content}\n" if content else ""
    if tag == "blockquote":
        return "\n" + "\n".join(f"> {line}" for line in content.splitlines()) + "\n"
    if tag == "tr":
        cells = [
            _render(child).strip()
            for child in element.children
            if isinstance(child, _Element) and child.tag in {"td", "th"}
        ]
        return "\n| " + " | ".join(cells) + " |\n" if cells else ""
    if tag in {"td", "th"}:
        return content
    if tag in _BLOCK_TAGS:
        content = re.sub(r"[ \t]+", " ", raw_content)
        content = re.sub(r" *\n *", "\n", content)
        content = re.sub(r"\n{3,}", "\n\n", content).strip()
        return f"\n{content}\n" if content else ""
    return content


def _article_node(root: _Element) -> _Element:
    all_elements = list(_elements(root))
    for tag in ("article", "main"):
        candidates = [node for node in all_elements if node.tag == tag]
        if candidates:
            return max(candidates, key=lambda node: len(_plain_text(node)))

    candidates = [
        node
        for node in all_elements
        if node.tag in {"div", "section"}
        and re.search(
            r"(?:article|content|entry|post|prose|story)",
            f"{node.attrs.get('id', '')} {node.attrs.get('class', '')}",
            flags=re.IGNORECASE,
        )
    ]
    return max(candidates, key=lambda node: len(_plain_text(node))) if candidates else root


@dataclass(frozen=True)
class HtmlArticle:
    title: str
    markdown: str
    url: str


def _validated_public_url(url: str) -> str:
    parts = urlsplit(url)
    if (
        parts.scheme.lower() not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError("Article URL must be a public HTTP or HTTPS URL.")

    try:
        port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
        addresses = {
            ipaddress.ip_address(result[4][0])
            for result in socket.getaddrinfo(
                parts.hostname, port, type=socket.SOCK_STREAM
            )
        }
    except (OSError, ValueError) as exc:
        raise ValueError(f"Could not resolve article host: {parts.hostname}") from exc

    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Article URL must resolve only to public IP addresses.")

    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path or "/", parts.query, ""))


def fetch_article(url: str) -> HtmlArticle:
    """Fetch an HTML article with bounded size and safe public-URL redirects."""
    current_url = _validated_public_url(url)
    session = requests.Session()
    headers = {
        "Accept": "text/html,application/xhtml+xml",
        "User-Agent": "LocalBookTranslator/1.0",
    }

    for redirect_count in range(_MAX_REDIRECTS + 1):
        response = session.get(
            current_url,
            headers=headers,
            timeout=REQUEST_TIMEOUT_SECONDS,
            allow_redirects=False,
            stream=True,
        )
        try:
            if response.is_redirect or response.is_permanent_redirect:
                location = response.headers.get("Location")
                if not location or redirect_count == _MAX_REDIRECTS:
                    raise RuntimeError("Article URL exceeded the redirect limit.")
                current_url = _validated_public_url(urljoin(current_url, location))
                continue

            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()
            if content_type and not (
                "text/html" in content_type or "application/xhtml+xml" in content_type
            ):
                raise ValueError(f"URL did not return an HTML page: {content_type}")

            content = bytearray()
            for block in response.iter_content(chunk_size=64 * 1024):
                content.extend(block)
                if len(content) > _MAX_PAGE_BYTES:
                    raise ValueError("Article HTML exceeds the 5 MB size limit.")
            detector = requests.compat.chardet
            apparent_encoding = (
                detector.detect(bytes(content))["encoding"] if detector else "utf-8"
            )
            encoding = apparent_encoding or response.encoding or "utf-8"
            source_html = content.decode(encoding, errors="replace")
            break
        finally:
            response.close()
    else:
        raise RuntimeError("Article URL exceeded the redirect limit.")

    parser = _DocumentParser()
    parser.feed(source_html)
    parser.close()

    article = _article_node(parser.root)
    title = next(
        (
            _plain_text(node)
            for node in _elements(article)
            if node.tag == "h1" and _plain_text(node)
        ),
        "",
    )
    if not title:
        title = next(
            (
                node.attrs.get("content", "").strip()
                for node in _elements(parser.root)
                if node.tag == "meta"
                and node.attrs.get("property", "").lower() == "og:title"
                and node.attrs.get("content", "").strip()
            ),
            "",
        )
    if not title:
        title = next(
            (
                _plain_text(node)
                for node in _elements(parser.root)
                if node.tag == "h1" and _plain_text(node)
            ),
            "",
        )
    if not title:
        title = next(
            (_plain_text(node) for node in _elements(parser.root) if node.tag == "title"),
            "",
        )

    markdown = re.sub(r"\n{3,}", "\n\n", _render(article)).strip()
    if not markdown:
        raise ValueError("No readable article text was found in the HTML page.")

    return HtmlArticle(title=title or "Article", markdown=markdown, url=current_url)
