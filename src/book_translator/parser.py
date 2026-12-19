"""Extract PDF text and images, preserving image insertion points as markers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling_core.types.doc import PictureItem
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption




@dataclass(frozen=True)
class ExtractedImage:
    """An extracted picture anchor and its optional saved bitmap."""

    image_id: str
    page_number: int | None
    path: Path | None


def _build_converter(*, extract_images: bool) -> DocumentConverter:
    """Configure Docling for text extraction, optionally including bitmaps."""
    pipeline_options = PdfPipelineOptions()
    pipeline_options.do_ocr = False
    pipeline_options.generate_picture_images = extract_images
    if extract_images:
        pipeline_options.images_scale = 1.5

    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(
                pipeline_options=pipeline_options
            )
        }
    )


def extract_document(
    pdf_path: Path,
    image_dir: Path,
    from_page: int = 1,
    to_page: int | None = None,
) -> tuple[str, list[ExtractedImage]]:
    """Extract Markdown and pictures from an inclusive, 1-based page range."""
    if from_page < 1:
        raise ValueError("from_page must be 1 or greater.")
    if to_page is not None and to_page < from_page:
        raise ValueError("to_page cannot be smaller than from_page.")

    image_dir.mkdir(parents=True, exist_ok=True)
    converter = _build_converter(extract_images=True)
    if to_page is not None:
        convert_options = {"page_range": (from_page, to_page)}
    elif from_page > 1:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError(
                "Open-ended page ranges require pypdf. Install it with: pip install pypdf"
            ) from exc
        page_count = len(PdfReader(str(pdf_path)).pages)
        convert_options = {"page_range": (from_page, page_count)}
    else:
        convert_options = {}

    result = converter.convert(str(pdf_path), **convert_options)
    document = result.document
    markdown = document.export_to_markdown()

    extracted: list[ExtractedImage] = []
    picture_items = [
        item
        for item, _level in document.iterate_items()
        if isinstance(item, PictureItem)
    ]

    # Keep one anchor for every Docling picture item, even if an item has no
    # exportable bitmap. This keeps later picture IDs aligned with Markdown.
    for picture in picture_items:
        image_id = f"IMAGE_{len(extracted) + 1:06d}"
        image_path: Path | None = None
        try:
            image = picture.get_image(document)
        except Exception:
            image = None

        if image is not None:
            image_path = image_dir / f"{image_id.lower()}.png"
            image.convert("RGB").save(
                image_path,
                format="PNG",
                optimize=True,
            )
            image_path = image_path.resolve()

        page_number = None
        if getattr(picture, "prov", None):
            page_number = picture.prov[0].page_no

        extracted.append(
            ExtractedImage(
                image_id=image_id,
                page_number=page_number,
                path=image_path,
            )
        )

    # Docling exports picture locations as <!-- image --> placeholders.
    # Replace them in reading order with stable tokens that survive translation.
    placeholder_count = len(re.findall(r"<!--\s*image\s*-->", markdown, flags=re.IGNORECASE))
    if placeholder_count != len(extracted):
        print(
            "Warning: Docling picture count and Markdown image-placeholder count "
            f"differ ({len(extracted)} pictures, {placeholder_count} placeholders). "
            "Some figures may not have a corresponding insertion point."
        )

    image_iterator = iter(extracted)

    def replace_placeholder(_match: re.Match[str]) -> str:
        """Replace one Docling image placeholder with its stable image token."""
        image = next(image_iterator, None)
        return f"[[[{image.image_id}]]]" if image else ""

    markdown = re.sub(
        r"<!--\s*image\s*-->",
        replace_placeholder,
        markdown,
        flags=re.IGNORECASE,
    )

    manifest_path = image_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            [
                {
                    "image_id": item.image_id,
                    "page_number": item.page_number,
                    "path": str(item.path) if item.path else None,
                }
                for item in extracted
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return markdown, extracted


def extract_document_markdown(
    pdf_path: Path,
    max_pages: int | None = None,
) -> str:
    """Extract Markdown without rendering picture files for glossary analysis."""
    converter = _build_converter(extract_images=False)
    options = {"page_range": (1, max_pages)} if max_pages else {}
    result = converter.convert(str(pdf_path), **options)
    return result.document.export_to_markdown()
