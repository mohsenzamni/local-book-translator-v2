"""Coordinate PDF extraction, cached translation, and final document output."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from book_translator.article_parser import ArticleImage, fetch_article
from book_translator.chunker import split_into_chunks
from book_translator.config import (
    CONTEXT_CHARS,
    DATA_DIR,
    DB_PATH,
    MAX_CHUNK_CHARS,
    OUTPUT_DIR,
    PROJECT_ROOT,
)
from book_translator.glossary import load_glossary
from book_translator.models import TextChunk
from book_translator.normalizer import normalize_text
from book_translator.pdf_writer import create_pdf
from book_translator.qa import validate_translation
from book_translator.storage import TranslationStorage
from book_translator.translator import Translator

if TYPE_CHECKING:
    from book_translator.parser import ExtractedImage


def document_id(
    path: Path,
    from_page: int = 1,
    to_page: int | None = None,
) -> str:
    """Create a stable cache identity from PDF bytes and the selected range."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)

    # Preserve the previous cache key for full-book and first-N-page runs.
    if from_page == 1:
        page_suffix = f"|pages={to_page}"
    else:
        page_suffix = f"|range={from_page}:{to_page}"
    digest.update(page_suffix.encode("utf-8"))
    return digest.hexdigest()


def _default_output_path(
    pdf_path: Path,
    from_page: int,
    to_page: int | None,
) -> Path:
    """Choose a descriptive output filename for a full book or page range."""
    if from_page == 1 and to_page is None:
        filename = f"{pdf_path.stem}-fa.pdf"
    else:
        end = str(to_page) if to_page is not None else "end"
        filename = f"{pdf_path.stem}-pages-{from_page}-{end}-fa.pdf"
    return OUTPUT_DIR / filename


def _default_article_output_path(title: str, url: str) -> Path:
    """Choose a filename from the article title, falling back to its host."""
    stem = re.sub(r"[^\w.-]+", "-", title, flags=re.UNICODE).strip("-.")
    if not stem:
        stem = urlsplit(url).hostname or "article"
    return OUTPUT_DIR / f"{stem[:100]}-fa.pdf"


def _translate_source(
    doc_id: str,
    source_markdown: str,
    output_path: Path,
    force: bool,
    images: list[ExtractedImage | ArticleImage] | None = None,
) -> None:
    """Normalize, cache, translate and render extracted document text."""
    source = normalize_text(source_markdown)
    chunks: list[TextChunk] = split_into_chunks(
        source,
        max_chars=MAX_CHUNK_CHARS,
        context_chars=CONTEXT_CHARS,
    )
    if not chunks:
        raise ValueError("No readable text was extracted from the source.")

    print(f"Prepared {len(chunks)} translation chunks.")
    storage = TranslationStorage(DB_PATH)
    storage.prepare_chunks(doc_id, chunks)
    if force:
        print("Force mode enabled. Clearing cached translations...")
        storage.clear_translations(doc_id)

    translator = Translator(load_glossary(PROJECT_ROOT / "glossary.json"))
    for chunk in chunks:
        translated = storage.get_translation(doc_id, chunk.index)
        if translated is None:
            translated = translator.translate(chunk.text, context=chunk.context)
            for warning in validate_translation(chunk.text, translated):
                print(f"QA warning, chunk {chunk.index + 1}: {warning}")
            storage.save_translation(doc_id, chunk.index, translated)
        print(f"Processed {chunk.index + 1}/{len(chunks)}")

    create_pdf(storage.get_all_translations(doc_id), output_path, images=images)
    print(f"Output created: {output_path}")


def translate_pdf(
    pdf_path: Path,
    output_path: Path | None = None,
    from_page: int = 1,
    to_page: int | None = None,
    force: bool = False,
    max_pages: int | None = None,
) -> None:
    """Translate a PDF page range and write its companion HTML and PDF files."""
    from book_translator.parser import extract_document

    if not pdf_path.is_file():
        raise FileNotFoundError(pdf_path)
    if max_pages is not None:
        if from_page != 1 or to_page is not None:
            raise ValueError("Do not combine --max-pages with page-range options.")
        to_page = max_pages
    if from_page < 1:
        raise ValueError("from_page must be 1 or greater.")
    if to_page is not None and to_page < from_page:
        raise ValueError("to_page cannot be smaller than from_page.")

    doc_id = document_id(pdf_path, from_page, to_page)
    image_dir = DATA_DIR / "images" / doc_id

    print(f"Extracting PDF pages {from_page} to {to_page or 'end'}...")
    source_markdown, images = extract_document(
        pdf_path,
        image_dir=image_dir,
        from_page=from_page,
        to_page=to_page,
    )
    final_output = output_path or _default_output_path(
        pdf_path, from_page, to_page
    )
    saved_image_count = sum(1 for image in images if image.path is not None)
    print(f"Saved {saved_image_count} images.")
    _translate_source(doc_id, source_markdown, final_output, force, images)


def translate_article_url(
    url: str,
    output_path: Path | None = None,
    force: bool = False,
) -> None:
    """Fetch an HTML article, translate it to Persian, and write HTML and PDF."""
    article = fetch_article(url)
    digest = hashlib.sha256(f"article|{article.url}".encode("utf-8")).hexdigest()
    final_output = output_path or _default_article_output_path(
        article.title, article.url
    )
    print(f"Extracted article: {article.title}")
    _translate_source(
        digest,
        article.markdown,
        final_output,
        force,
        article.images,
    )
