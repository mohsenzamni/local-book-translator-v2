"""Fetch public HTML pages and extract their readable article content."""

from __future__ import annotations

import hashlib
import ipaddress
import re
import socket
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import requests

from book_translator.config import DATA_DIR, REQUEST_TIMEOUT_SECONDS

_MAX_PAGE_BYTES = 5 * 1024 * 1024
_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_MAX_REDIRECTS = 5
_IMAGE_TYPES = {
    "image/avif": ".avif",
    "image/gif": ".gif",
    "image/jpg": ".jpg",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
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
_IMAGE_MARKER = re.compile(r"\[\[\[IMAGE_\d{6}\]\]\]", re.IGNORECASE)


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


def _image_source(attrs: dict[str, str]) -> str:
    for name in ("data-src", "data-lazy-src", "data-original", "src"):
        source = attrs.get(name, "").strip()
        if source and not source.lower().startswith("data:"):
            return source

    for name in ("data-srcset", "srcset"):
        srcset = attrs.get(name, "").strip()
        for candidate in srcset.split(","):
            source = candidate.strip().split(maxsplit=1)[0] if candidate.strip() else ""
            if source and not source.lower().startswith("data:"):
                return source

    return ""


def _render(
    element: _Element,
    base_url: str = "",
    image_sources: list[str] | None = None,
) -> str:
    tag = element.tag
    if tag in _IGNORED_TAGS:
        return ""
    if tag == "br":
        return "\n"
    if tag == "img":
        src = _image_source(element.attrs)
        if src and image_sources is not None:
            image_id = f"IMAGE_{len(image_sources) + 1:06d}"
            image_sources.append(urljoin(base_url, src))
            return f"[[[{image_id}]]]"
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
                content = _render(child, base_url, image_sources).strip()
                if content:
                    prefix = f"{number}. " if tag == "ol" else "- "
                    items.append(prefix + content)
                    number += 1
        return "\n" + "\n".join(items) + "\n" if items else ""

    if tag == "a":
        text = "".join(
            _render(child, base_url, image_sources)
            if isinstance(child, _Element)
            else child
            for child in element.children
        ).strip()
        href = urljoin(base_url, element.attrs.get("href", "").strip())
        if text and href.startswith(("http://", "https://")):
            href = quote(href, safe=":/?#@!$&'*+,;=%")
            if _IMAGE_MARKER.search(text):
                linked_images = _IMAGE_MARKER.sub(
                    lambda match: f"{match.group(0)}({href})",
                    text,
                )
                linked_text = _IMAGE_MARKER.sub("", text).strip()
                if linked_text:
                    return f"[{linked_text}]({href}) {linked_images}"
                return linked_images
            return f"[{text}]({href})"
        return text

    if tag == "table":
        rows = []
        for child in element.children:
            if not isinstance(child, _Element):
                continue
            if child.tag == "tr":
                rows.append(child)
            elif child.tag in {"thead", "tbody", "tfoot"}:
                rows.extend(
                    row
                    for row in child.children
                    if isinstance(row, _Element) and row.tag == "tr"
                )
        if not rows:
            return ""

        rendered_rows = [
            _render(row, base_url, image_sources).strip()
            for row in rows
        ]
        first_row_cell_count = sum(
            1
            for child in rows[0].children
            if isinstance(child, _Element) and child.tag in {"td", "th"}
        )
        separator = "| " + " | ".join(
            "---" for _ in range(first_row_cell_count)
        ) + " |"
        return (
            "\n"
            + rendered_rows[0]
            + "\n"
            + separator
            + (
                "\n" + "\n".join(rendered_rows[1:])
                if len(rendered_rows) > 1
                else ""
            )
            + "\n"
        )

    if tag == "tr":
        cells = [
            _render(child, base_url, image_sources).strip()
            for child in element.children
            if isinstance(child, _Element) and child.tag in {"td", "th"}
        ]
        return "\n| " + " | ".join(cells) + " |\n" if cells else ""

    raw_content = "".join(
        _render(child, base_url, image_sources)
        if isinstance(child, _Element)
        else child
        for child in element.children
    )
    content = re.sub(r"[ \t\r\n]+", " ", raw_content).strip()

    if re.fullmatch(r"h[1-6]", tag):
        return f"\n{'#' * int(tag[1])} {content}\n" if content else ""
    if tag == "blockquote":
        return "\n" + "\n".join(f"> {line}" for line in content.splitlines()) + "\n"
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
class ArticleImage:
    image_id: str
    path: Path | None


@dataclass(frozen=True)
class HtmlArticle:
    title: str
    markdown: str
    url: str
    images: list[ArticleImage] = field(default_factory=list)


def _validated_public_url(url: str) -> str:
    parts = urlsplit(url)
    if (
        parts.scheme.lower() not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError("URL must be a public HTTP or HTTPS URL.")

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


def _download_image(url: str, destination: Path) -> Path:
    """Download a bounded raster image from a public URL."""
    current_url = _validated_public_url(url)
    session = requests.Session()
    headers = {
        "Accept": ", ".join(_IMAGE_TYPES),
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
                    raise RuntimeError("Article image exceeded the redirect limit.")
                current_url = _validated_public_url(urljoin(current_url, location))
                continue

            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            media_type = content_type.split(";", 1)[0].strip().lower()
            extension = _IMAGE_TYPES.get(media_type)
            if extension is None:
                raise ValueError(f"Unsupported article image type: {content_type}")

            content = bytearray()
            for block in response.iter_content(chunk_size=64 * 1024):
                content.extend(block)
                if len(content) > _MAX_IMAGE_BYTES:
                    raise ValueError("Article image exceeds the 10 MB size limit.")
            if not content:
                raise ValueError("Article image is empty.")

            image_path = destination.with_suffix(extension)
            image_path.parent.mkdir(parents=True, exist_ok=True)
            image_path.write_bytes(content)
            return image_path
        finally:
            response.close()

    raise RuntimeError("Article image exceeded the redirect limit.")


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

    image_sources: list[str] = []
    markdown = re.sub(
        r"\n{3,}",
        "\n\n",
        _render(article, current_url, image_sources),
    ).strip()
    if not markdown:
        raise ValueError("No readable article text was found in the HTML page.")

    image_dir = DATA_DIR / "images" / "articles" / hashlib.sha256(
        current_url.encode("utf-8")
    ).hexdigest()
    downloaded: dict[str, Path | None] = {}
    images: list[ArticleImage] = []
    for index, image_url in enumerate(image_sources, start=1):
        image_id = f"IMAGE_{index:06d}"
        if image_url not in downloaded:
            try:
                downloaded[image_url] = _download_image(
                    image_url,
                    image_dir / image_id.lower(),
                )
            except (
                OSError,
                requests.RequestException,
                RuntimeError,
                ValueError,
            ) as exc:
                print(f"Warning: could not fetch article image {image_url}: {exc}")
                downloaded[image_url] = None
        images.append(
            ArticleImage(image_id=image_id, path=downloaded[image_url])
        )

    return HtmlArticle(
        title=title or "Article",
        markdown=markdown,
        url=current_url,
        images=images,
    )
