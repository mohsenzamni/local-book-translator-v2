
"""Render translated Markdown as RTL HTML and print it with a local browser."""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable

from book_translator.config import FONT_PATH


_IMAGE_MARKER = re.compile(r"\[\[\[(IMAGE_\d{6})\]\]\]", re.IGNORECASE)
_IMAGE_WITH_LINK = re.compile(
    r"\[\[\[(?P<image_id>IMAGE_\d{6})\]\]\]"
    r"(?:\((?P<href>https?://[^)\s]+)\))?",
    re.IGNORECASE,
)

_DIGITS = "0-9۰-۹٠-٩"

_QUOTED_LATIN = re.compile(
    r"«[^»\n]*[A-Za-z][^»\n]*»"
    r"|“[^”\n]*[A-Za-z][^”\n]*”"
    r"|‘[^’\n]*[A-Za-z][^’\n]*’"
    r'|"[^"\n]*[A-Za-z][^"\n]*"'
    r"|'[^'\n]*[A-Za-z][^'\n]*'"
)

_URL_OR_EMAIL = re.compile(
    r"(?:https?://|www\.)[^\s<>]+"
    r"|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"
)

_LATIN_RUN = re.compile(
    r"(?<![A-Za-z0-9])"
    r"[A-Za-z0-9]+"
    r"(?:['’][A-Za-z0-9]+)*"
    r"(?:[ \t]+[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*)*"
    r"(?:[-._:/][A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*(?:[ \t]+[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*)*)*"
    r"(?![A-Za-z0-9])"
)

# A footnote definition must start a paragraph with its number.
_FOOTNOTE_DEFINITION = re.compile(
    rf"^\s*([{_DIGITS}]{{1,3}})[.)]?\s+(.+)$",
    re.DOTALL,
)

# References are recognized when a number follows sentence punctuation.
# Examples: "... .3", "... . ۳", "... »۳"
_FOOTNOTE_REFERENCE = re.compile(
    rf"(?<=[.!?؟؛:»”])\s*([{_DIGITS}]{{1,3}})(?=\s|$|[،,.؛:!?؟])"
)

_DIGIT_TRANSLATION = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)


def _normalize_number(number: str) -> str:
    """Convert Persian and Arabic-Indic digits to ASCII for matching."""
    return number.translate(_DIGIT_TRANSLATION)


def _paragraphs(markdown: str) -> list[str]:
    """Split Markdown into paragraphs, preserving paragraph content."""
    normalized = (
        markdown.replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    return [
        part.strip()
        for part in re.split(r"\n\s*\n", normalized)
        if part.strip()
    ]


def _collect_footnote_ids(translations: list[str]) -> set[str]:
    """
    Find footnote numbers that have both:
    - A paragraph beginning with that number.
    - At least one matching inline reference.
    """
    definitions: set[str] = set()
    references: set[str] = set()

    for translation in translations:
        for paragraph in _paragraphs(translation):
            definition = _FOOTNOTE_DEFINITION.match(paragraph)

            if definition:
                definitions.add(
                    _normalize_number(definition.group(1))
                )

            for match in _FOOTNOTE_REFERENCE.finditer(paragraph):
                references.add(
                    _normalize_number(match.group(1))
                )

    return definitions & references


def _mark_footnote_references(
    fragment: str,
    footnote_ids: set[str],
) -> str:
    """Convert recognized inline footnote numbers into superscript HTML."""
    if not footnote_ids:
        return fragment

    def replace(match: re.Match[str]) -> str:
        """Wrap only numbers confirmed as footnote references."""
        number = match.group(1)

        if _normalize_number(number) not in footnote_ids:
            return match.group(0)

        return (
            match.group(0)[:-len(number)]
            + f'<sup class="footnote-ref">{number}</sup>'
        )

    return _FOOTNOTE_REFERENCE.sub(replace, fragment)


def _inline_markdown(text: str) -> str:
    """Convert a small, safe subset of Markdown inline syntax to HTML."""
    text = html.escape(html.unescape(text), quote=False)

    # Inline code
    text = re.sub(
        r"`([^`]+)`",
        r"<code>\1</code>",
        text,
    )

    # Links
    text = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2">\1</a>',
        text,
    )

    # Bold and italic
    text = re.sub(
        r"\*\*(.+?)\*\*",
        r"<strong>\1</strong>",
        text,
    )
    text = re.sub(
        r"(?<!\*)\*([^*]+)\*(?!\*)",
        r"<em>\1</em>",
        text,
    )

    return text


class _LatinRunIsolator(HTMLParser):
    """Wrap Latin phrases, URLs and quoted English text in LTR isolation."""

    _BLOCKED_TAGS = {"code", "pre", "bdi", "a"}

    def __init__(self) -> None:
        """Initialize buffers for rebuilding parsed HTML with LTR spans."""
        super().__init__(convert_charrefs=False)
        self.parts: list[str] = []
        self.stack: list[str] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        """Preserve tags and track nesting for bidirectional isolation."""
        attributes = "".join(
            f' {name}="{html.escape(value or "", quote=True)}"'
            for name, value in attrs
        )
        self.parts.append(f"<{tag}{attributes}>")
        self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        """Preserve a closing tag and remove its matching open stack entry."""
        self.parts.append(f"</{tag}>")

        if tag in self.stack:
            reverse_index = self.stack[::-1].index(tag)
            del self.stack[len(self.stack) - reverse_index - 1:]

    def handle_startendtag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        """Preserve a self-closing tag and its escaped attributes."""
        attributes = "".join(
            f' {name}="{html.escape(value or "", quote=True)}"'
            for name, value in attrs
        )
        self.parts.append(f"<{tag}{attributes}/>")

    def handle_data(self, data: str) -> None:
        """Escape text and isolate Latin segments outside blocked elements."""
        if any(tag in self._BLOCKED_TAGS for tag in self.stack):
            self.parts.append(html.escape(data, quote=False))
            return

        special_pattern = re.compile(
            rf"(?:{_QUOTED_LATIN.pattern})|(?:{_URL_OR_EMAIL.pattern})"
        )

        last = 0

        for match in special_pattern.finditer(data):
            self._append_latin_segments(data[last:match.start()])
            self.parts.append(
                '<bdi dir="ltr">'
                + html.escape(match.group(0), quote=False)
                + "</bdi>"
            )
            last = match.end()

        self._append_latin_segments(data[last:])

    def _append_latin_segments(self, data: str) -> None:
        """Split text around Latin runs and wrap each run in a left-to-right span."""
        last = 0

        for match in _LATIN_RUN.finditer(data):
            self.parts.append(
                html.escape(data[last:match.start()], quote=False)
            )
            self.parts.append(
                '<bdi dir="ltr">'
                + html.escape(match.group(0), quote=False)
                + "</bdi>"
            )
            last = match.end()

        self.parts.append(html.escape(data[last:], quote=False))

    def handle_entityref(self, name: str) -> None:
        """Preserve an existing named HTML entity."""
        self.parts.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        """Preserve an existing numeric HTML character reference."""
        self.parts.append(f"&#{name};")


def _isolate_latin_runs(fragment: str) -> str:
    """Add left-to-right isolation around Latin text in an HTML fragment."""
    parser = _LatinRunIsolator()
    parser.feed(fragment)
    parser.close()
    return "".join(parser.parts)


def _is_table_separator(line: str) -> bool:
    """Recognize the Markdown separator row that follows a table header."""
    cells = line.strip().strip("|").split("|")
    return bool(cells) and all(
        re.fullmatch(r"\s*:?-{3,}:?\s*", cell)
        for cell in cells
    )


def _table_cells(line: str) -> list[str]:
    """Split a pipe-delimited Markdown row into trimmed cell values."""
    return [
        cell.strip()
        for cell in line.strip().strip("|").split("|")
    ]


def _image_map(images: Iterable[object] | None) -> dict[str, Path]:
    """Build an exact image_id -> file path mapping."""
    result: dict[str, Path] = {}

    for image in images or []:
        image_id = getattr(image, "image_id", None)
        image_path = getattr(image, "path", None)

        if not image_id or not image_path:
            continue

        path = Path(image_path)

        if path.is_file():
            result[str(image_id).upper()] = path.resolve()

    return result


def _render_image(image_id: str, images: dict[str, Path]) -> str:
    """Render one image marker at its original position."""
    path = images.get(image_id.upper())

    if path is None or not path.is_file():
        return (
            '<div class="missing-image">'
            f"[تصویر {html.escape(image_id)} در دسترس نیست]"
            "</div>"
        )

    image_url = path.as_uri()
    safe_alt = html.escape(image_id, quote=True)

    return (
        '<figure class="document-image">'
        f'<img src="{image_url}" alt="{safe_alt}">'
        "</figure>"
    )


def _render_text_with_images(
    text: str,
    images: dict[str, Path],
    paragraph_tag: str = "p",
    footnote_ids: set[str] | None = None,
) -> list[str]:
    """Split text around image markers and render images at their positions."""
    output: list[str] = []
    last = 0
    footnote_ids = footnote_ids or set()

    for match in _IMAGE_WITH_LINK.finditer(text):
        before = text[last:match.start()].strip()

        if before:
            content = _inline_markdown(before)
            content = _mark_footnote_references(content, footnote_ids)
            content = _isolate_latin_runs(content)

            output.append(
                f'<{paragraph_tag} dir="rtl">{content}</{paragraph_tag}>'
            )

        image = _render_image(match.group("image_id"), images)
        href = match.group("href")
        if href:
            image = f'<a href="{html.escape(href, quote=True)}">{image}</a>'
        output.append(image)
        last = match.end()

    remaining = text[last:].strip()

    if remaining:
        content = _inline_markdown(remaining)
        content = _mark_footnote_references(content, footnote_ids)
        content = _isolate_latin_runs(content)

        output.append(
            f'<{paragraph_tag} dir="rtl">{content}</{paragraph_tag}>'
        )

    return output


def _render_footnote(
    number: str,
    text: str,
) -> str:
    """Render a footnote definition as a visually distinct block."""
    content = _isolate_latin_runs(_inline_markdown(text))

    return (
        '<div class="footnote" dir="rtl">'
        f'<span class="footnote-number">{html.escape(number)}</span>'
        f'<span class="footnote-text">{content}</span>'
        '</div>'
    )


def markdown_to_html(
    markdown: str,
    images: dict[str, Path] | None = None,
    footnote_ids: set[str] | None = None,
) -> str:
    """Render Markdown structures, images and footnotes."""
    images = images or {}
    footnote_ids = footnote_ids or set()

    lines = (
        markdown.replace("\r\n", "\n")
        .replace("\r", "\n")
        .split("\n")
    )

    output: list[str] = []
    footnotes: list[str] = []

    paragraph: list[str] = []
    list_items: list[str] = []
    quote_lines: list[str] = []
    code_lines: list[str] = []

    list_type: str | None = None
    in_code = False

    def flush_paragraph() -> None:
        """Render buffered paragraph text or extract a recognized footnote."""
        if not paragraph:
            return

        text = " ".join(paragraph).strip()
        paragraph.clear()

        definition = _FOOTNOTE_DEFINITION.match(text)

        if definition:
            number = definition.group(1)
            normalized_number = _normalize_number(number)

            if normalized_number in footnote_ids:
                footnotes.append(
                    _render_footnote(number, definition.group(2))
                )
                return

        output.extend(
            _render_text_with_images(
                text,
                images,
                footnote_ids=footnote_ids,
            )
        )

    def flush_list() -> None:
        """Render buffered list items using the current list type."""
        nonlocal list_type

        if not list_items:
            return

        tag = list_type or "ul"
        items = []

        for item in list_items:
            if _IMAGE_MARKER.search(item):
                content = "".join(
                    _render_text_with_images(
                        item,
                        images,
                        footnote_ids=footnote_ids,
                    )
                )
                items.append(f'<li dir="rtl">{content}</li>')
                continue

            content = _inline_markdown(item)
            content = _mark_footnote_references(
                content,
                footnote_ids,
            )
            content = _isolate_latin_runs(content)
            items.append(f'<li dir="rtl">{content}</li>')

        output.append(f"<{tag}>{''.join(items)}</{tag}>")
        list_items.clear()
        list_type = None

    def flush_quote() -> None:
        """Render buffered Markdown quote lines as one blockquote."""
        if quote_lines:
            text = " ".join(quote_lines)
            if _IMAGE_MARKER.search(text):
                content = "".join(
                    _render_text_with_images(
                        text,
                        images,
                        footnote_ids=footnote_ids,
                    )
                )
                output.append(
                    f'<blockquote dir="rtl">{content}</blockquote>'
                )
                quote_lines.clear()
                return

            content = _inline_markdown(text)
            content = _mark_footnote_references(
                content,
                footnote_ids,
            )
            content = _isolate_latin_runs(content)

            output.append(
                f'<blockquote dir="rtl"><p>{content}</p></blockquote>'
            )
            quote_lines.clear()

    def flush_code() -> None:
        """Render buffered code lines without applying RTL text processing."""
        if code_lines:
            content = html.escape("\n".join(code_lines))
            output.append(
                f'<pre dir="ltr"><code>{content}</code></pre>'
            )
            code_lines.clear()

    def flush_all() -> None:
        """Flush prose, list, and quote buffers at a block boundary."""
        flush_paragraph()
        flush_list()
        flush_quote()

    index = 0

    while index < len(lines):
        line = lines[index].strip()

        if in_code:
            if line.startswith("```") or line.startswith("~~~"):
                flush_code()
                in_code = False
            else:
                code_lines.append(lines[index])

            index += 1
            continue

        if line.startswith("```") or line.startswith("~~~"):
            flush_all()
            in_code = True
            index += 1
            continue

        image_match = _IMAGE_MARKER.fullmatch(line)

        if image_match:
            flush_all()
            output.append(
                _render_image(image_match.group(1), images)
            )
            index += 1
            continue

        if line.lower() == "<!-- image -->":
            flush_all()
            index += 1
            continue

        if not line:
            flush_all()
            index += 1
            continue

        # Markdown table
        if (
            "|" in line
            and index + 1 < len(lines)
            and _is_table_separator(lines[index + 1].strip())
        ):
            flush_all()

            headers = _table_cells(line)
            index += 2
            rows = []

            while index < len(lines) and "|" in lines[index]:
                rows.append(_table_cells(lines[index]))
                index += 1

            header_html = "".join(
                "<th>"
                + (
                    "".join(
                        _render_text_with_images(
                            cell,
                            images,
                            footnote_ids=footnote_ids,
                        )
                    )
                    if _IMAGE_MARKER.search(cell)
                    else _isolate_latin_runs(
                        _mark_footnote_references(
                            _inline_markdown(cell),
                            footnote_ids,
                        )
                    )
                )
                + "</th>"
                for cell in headers
            )

            body_html = []

            for row in rows:
                cells = "".join(
                    "<td>"
                    + (
                        "".join(
                            _render_text_with_images(
                                cell,
                                images,
                                footnote_ids=footnote_ids,
                            )
                        )
                        if _IMAGE_MARKER.search(cell)
                        else _isolate_latin_runs(
                            _mark_footnote_references(
                                _inline_markdown(cell),
                                footnote_ids,
                            )
                        )
                    )
                    + "</td>"
                    for cell in row
                )
                body_html.append(f"<tr>{cells}</tr>")

            output.append(
                '<div class="table-container"><table>'
                f"<thead><tr>{header_html}</tr></thead>"
                f"<tbody>{''.join(body_html)}</tbody>"
                "</table></div>"
            )
            continue

        # Headings
        heading = re.match(r"^(#{1,6})\s+(.+)$", line)

        if heading:
            flush_all()

            level = len(heading.group(1))
            heading_text = heading.group(2)

            if _IMAGE_MARKER.search(heading_text):
                output.extend(
                    _render_text_with_images(
                        heading_text,
                        images,
                        footnote_ids=footnote_ids,
                    )
                )
            else:
                content = _inline_markdown(heading_text)
                content = _mark_footnote_references(
                    content,
                    footnote_ids,
                )
                content = _isolate_latin_runs(content)

                output.append(
                    f'<h{level} dir="rtl">{content}</h{level}>'
                )

            index += 1
            continue

        if re.fullmatch(r"[-*_]{3,}", line):
            flush_all()
            output.append("<hr>")
            index += 1
            continue

        if line.startswith(">"):
            flush_paragraph()
            flush_list()
            quote_lines.append(line[1:].strip())
            index += 1
            continue

        flush_quote()

        unordered = re.match(r"^[-+*]\s+(.+)$", line)
        ordered = re.match(r"^\d+[.)]\s+(.+)$", line)

        if unordered or ordered:
            flush_paragraph()

            current_type = "ol" if ordered else "ul"

            if list_type and list_type != current_type:
                flush_list()

            list_type = current_type
            item_text = (ordered or unordered).group(1)
            list_items.append(item_text)

            index += 1
            continue

        flush_list()

        paragraph.append(line)
        index += 1

    flush_all()

    if in_code:
        flush_code()

    # Footnotes are placed after the content of this translated chunk.
    if footnotes:
        output.append(
            '<div class="footnotes">'
            '<div class="footnotes-separator"></div>'
            + "".join(footnotes)
            + '</div>'
        )

    return "\n".join(output)


def _find_browser() -> Path:
    """Find Chrome or Edge without requiring a Python browser package."""
    configured = os.getenv("CHROME_PATH")

    if configured:
        path = Path(configured).expanduser()

        if path.is_file():
            return path

        raise FileNotFoundError(
            f"CHROME_PATH does not point to a browser: {path}"
        )

    executable_names = (
        "chrome",
        "chrome.exe",
        "msedge",
        "msedge.exe",
        "google-chrome",
        "chromium",
    )

    for name in executable_names:
        found = shutil.which(name)

        if found:
            return Path(found)

    candidates = []

    for variable in (
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "LOCALAPPDATA",
    ):
        base = os.getenv(variable)

        if not base:
            continue

        root = Path(base)

        candidates.extend(
            [
                root / "Google/Chrome/Application/chrome.exe",
                root / "Microsoft/Edge/Application/msedge.exe",
            ]
        )

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    raise FileNotFoundError(
        "Chrome or Microsoft Edge was not found. "
        "Install one of them or set CHROME_PATH to its executable."
    )


def _build_html(
    translations: list[str],
    images: dict[str, Path] | None = None,
) -> str:
    """Assemble a complete RTL HTML document with print-oriented styling."""
    images = images or {}
    footnote_ids = _collect_footnote_ids(translations)

    sections = []

    for translation in translations:
        if not translation.strip():
            continue

        sections.append(
            "<section>"
            + markdown_to_html(
                translation,
                images,
                footnote_ids,
            )
            + "</section>"
        )

    font_css = ""

    if FONT_PATH.is_file():
        font_url = FONT_PATH.resolve().as_uri()

        font_css = f"""
        @font-face {{
            font-family: "Vazirmatn";
            src: url("{font_url}") format("truetype");
            font-weight: 100 900;
            font-style: normal;
        }}
        """

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Persian Book</title>

<style>
{font_css}

@page {{
    size: A4;
    margin: 22mm 20mm 22mm 20mm;
}}

* {{
    box-sizing: border-box;
}}

html {{
    direction: rtl;
}}

body {{
    direction: rtl;
    font-family: "Vazirmatn", Tahoma, sans-serif;
    font-size: 11pt;
    line-height: 2;
    color: #202124;
    margin: 0;
    padding: 0;
}}

section {{
    direction: rtl;
    margin: 0 0 1.5em;
}}

p, li, blockquote, h1, h2, h3, h4, h5, h6 {{
    direction: rtl;
}}

bdi {{
    direction: ltr;
    unicode-bidi: isolate;
}}

p {{
    direction: rtl;
    text-align: justify;
    text-align-last: start;
    margin: 0 0 1em;
    orphans: 3;
    widows: 3;
}}

h1, h2, h3, h4, h5, h6 {{
    direction: rtl;
    text-align: start;
    line-height: 1.7;
    font-weight: bold;
    margin: 1.5em 0 0.6em;
    break-after: avoid;
}}

h1 {{ font-size: 25pt; }}
h2 {{ font-size: 20pt; }}
h3 {{ font-size: 16pt; }}
h4 {{ font-size: 14pt; }}

ul, ol {{
    direction: rtl;
    padding-right: 1.8em;
    padding-left: 0;
    margin: 0 0 1.2em;
}}

li {{
    direction: rtl;
    text-align: justify;
    margin-bottom: 0.45em;
    padding-right: 0.2em;
}}

blockquote {{
    direction: rtl;
    margin: 1.3em 0;
    padding: 0.6em 1.2em;
    border-right: 3px solid #999;
    color: #444;
    background: #f8f8f8;
    break-inside: avoid;
}}

code, pre {{
    font-family: Consolas, monospace;
    direction: ltr;
    unicode-bidi: isolate;
}}

code {{
    font-size: 0.9em;
}}

pre {{
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    text-align: left;
    padding: 12px;
    background: #f3f4f6;
    border-radius: 5px;
    line-height: 1.5;
    break-inside: avoid;
}}

.table-container {{
    width: 100%;
    overflow: visible;
    margin: 1.5em 0;
}}

table {{
    width: 100%;
    border-collapse: collapse;
    direction: rtl;
    font-size: 9.5pt;
}}

th, td {{
    border: 1px solid #ccc;
    padding: 7px 9px;
    direction: rtl;
    unicode-bidi: isolate;
    text-align: start;
    vertical-align: top;
}}

th {{
    background: #f0f0f0;
    font-weight: bold;
}}

.document-image {{
    direction: ltr;
    text-align: center;
    margin: 1.5em auto;
    break-inside: avoid;
    page-break-inside: avoid;
    max-width: 100%;
}}

.document-image img {{
    display: block;
    max-width: 100%;
    max-height: 220mm;
    width: auto;
    height: auto;
    object-fit: contain;
    margin: 0 auto;
}}

.missing-image {{
    direction: rtl;
    text-align: center;
    color: #999;
    border: 1px dashed #aaa;
    padding: 10px;
    margin: 1em 0;
}}

.footnote-ref {{
    display: inline;
    direction: ltr;
    unicode-bidi: isolate;
    font-size: 0.72em;
    line-height: 0;
    vertical-align: super;
    margin-inline: 0.08em;
}}

.footnotes {{
    direction: rtl;
    margin-top: 1.8em;
    padding-top: 0.4em;
    break-inside: auto;
}}

.footnotes-separator {{
    width: 28%;
    border-top: 1px solid #aaa;
    margin: 0 0 0.8em auto;
}}

.footnote {{
    direction: rtl;
    display: flex;
    align-items: baseline;
    gap: 0.45em;
    font-size: 9pt;
    line-height: 1.8;
    color: #444;
    margin: 0 0 0.5em;
    break-inside: avoid;
}}

.footnote-number {{
    direction: ltr;
    unicode-bidi: isolate;
    flex: 0 0 auto;
    font-weight: bold;
}}

.footnote-text {{
    direction: rtl;
    text-align: justify;
}}

a {{
    color: inherit;
    text-decoration: none;
}}

hr {{
    border: 0;
    border-top: 1px solid #ddd;
    margin: 1.5em 0;
}}

@media print {{
    body {{
        -webkit-print-color-adjust: exact;
        print-color-adjust: exact;
    }}

    section {{
        break-inside: auto;
    }}
}}
</style>
</head>

<body>
<main>
{''.join(sections)}
</main>
</body>
</html>
"""


def create_pdf(
    translations: list[str],
    output_path: Path,
    images: list[object] | None = None,
) -> None:
    """Create a Persian PDF using Chrome or Edge headless printing."""
    if not translations:
        raise ValueError("No translations were provided.")

    if not FONT_PATH.is_file():
        print(
            "Warning: Vazirmatn font not found. "
            "Using the browser's fallback Persian font."
        )

    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    image_paths = _image_map(images)

    marker_ids = {
        match.group(1).upper()
        for translation in translations
        for match in _IMAGE_MARKER.finditer(translation)
    }

    missing_ids = sorted(marker_ids - image_paths.keys())

    if missing_ids:
        print(
            "Warning: image files not found for: "
            + ", ".join(missing_ids)
        )

    unused_ids = sorted(image_paths.keys() - marker_ids)

    if unused_ids:
        print(
            "Warning: extracted images without a translation marker "
            "were not appended to the end of the PDF: "
            + ", ".join(unused_ids)
        )

    footnote_ids = _collect_footnote_ids(translations)
    print(f"Footnote references detected: {len(footnote_ids)}")

    html_path = output_path.with_suffix(".html")

    html_path.write_text(
        _build_html(translations, image_paths),
        encoding="utf-8",
    )

    browser = _find_browser()
    pdf_path = output_path.as_posix()

    command = [
        str(browser),
        "--headless",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-pdf-header-footer",
        "--allow-file-access-from-files",
        f"--print-to-pdf={pdf_path}",
        html_path.resolve().as_uri(),
    ]

    print(f"Browser: {browser}")
    print(f"HTML: {html_path}")
    print("Generating PDF with Chromium...")

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "Browser timed out while generating the PDF."
        ) from exc

    if result.returncode != 0:
        raise RuntimeError(
            "PDF generation failed.\n"
            f"STDOUT:\n{result.stdout}\n"
            f"STDERR:\n{result.stderr}"
        )

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError(
            "Browser finished but the PDF file was not created."
        )

    print(f"PDF created: {output_path}")
    print(f"PDF size: {output_path.stat().st_size:,} bytes")
    print(f"Images available: {len(image_paths)}")
