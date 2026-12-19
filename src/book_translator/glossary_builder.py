"""Build candidate and review files from a PDF book or HTML article."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from book_translator.config import DATA_DIR, PROJECT_ROOT
from book_translator.glossary_analyzer import (
    AUTO_APPROVE_CONFIDENCE,
    GlossaryAnalyzer,
)
from book_translator.glossary_extractor import (
    extract_candidates,
    load_extraction_cache,
    save_extraction_cache,
)
from book_translator.normalizer import normalize_text


def _sha256(path: Path) -> str:
    """Hash a file incrementally to avoid loading the complete PDF into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_json(path: Path, data: Any) -> None:
    """Atomically replace a JSON output file after writing its temporary copy."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(path)


def _write_review_csv(path: Path, terms: list[dict]) -> None:
    """Export review rows as a spreadsheet-friendly UTF-8 CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "term", "variants", "frequency", "classification", "category",
        "definition", "ambiguity", "suggested_translation",
        "approved_translation", "confidence", "status", "contexts",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for term in terms:
            row = dict(term)
            row["variants"] = " || ".join(row.get("variants") or [])
            row["contexts"] = " || ".join(row.get("contexts") or [])
            writer.writerow(row)


def _write_approved_glossary(path: Path, terms: list[dict]) -> None:
    """Write only explicitly approved, non-empty term translations."""
    glossary = {}
    for item in terms:
        if item.get("status") != "approved":
            continue
        source = str(item.get("term", "")).strip()
        target = str(item.get("approved_translation", "")).strip()
        if source and target:
            glossary[source] = target
    _write_json(path, glossary)


def build_glossary(
    pdf_path: Path,
    *,
    output_dir: Path,
    min_frequency: int = 2,
    max_candidates: int = 300,
    batch_size: int = 35,
    no_ai: bool = False,
    refresh_extraction: bool = False,
) -> list[dict]:
    """Extract candidates, optionally analyze them, and write review artifacts."""
    if not pdf_path.is_file():
        raise FileNotFoundError(pdf_path)
    if max_candidates < 1:
        raise ValueError("max_candidates must be at least 1.")

    output_dir.mkdir(parents=True, exist_ok=True)
    cache_path = DATA_DIR / "extracted" / f"{pdf_path.stem}.glossary-source.json"
    pdf_hash = _sha256(pdf_path)

    source = None if refresh_extraction else load_extraction_cache(
        cache_path, pdf_sha256=pdf_hash
    )
    if source is None:
        from book_translator.parser import extract_document_markdown

        print("Extracting the complete book (no translation will be performed)...")
        source = normalize_text(extract_document_markdown(pdf_path))
        if not source:
            raise ValueError("No text was extracted from the PDF.")
        save_extraction_cache(cache_path, pdf_sha256=pdf_hash, text=source)
    else:
        print("Using cached full-book extraction.")

    return _build_from_text(
        source, output_dir=output_dir, min_frequency=min_frequency,
        max_candidates=max_candidates, batch_size=batch_size, no_ai=no_ai,
    )


def build_article_glossary(
    url: str,
    *,
    output_dir: Path,
    min_frequency: int = 2,
    max_candidates: int = 300,
    batch_size: int = 35,
    no_ai: bool = False,
) -> list[dict]:
    """Fetch an article and generate the same review files as a PDF build."""
    from book_translator.article_parser import fetch_article

    if max_candidates < 1:
        raise ValueError("max_candidates must be at least 1.")
    article = fetch_article(url)
    source = normalize_text(article.markdown)
    if not source:
        raise ValueError("No text was extracted from the article.")
    print(f"Extracted article: {article.title}")
    return _build_from_text(
        source, output_dir=output_dir, min_frequency=min_frequency,
        max_candidates=max_candidates, batch_size=batch_size, no_ai=no_ai,
        article=True,
    )


def _build_from_text(
    source: str,
    *,
    output_dir: Path,
    min_frequency: int,
    max_candidates: int,
    batch_size: int,
    no_ai: bool,
    article: bool = False,
) -> list[dict]:
    """Extract terminology and write the shared glossary review artifacts."""
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"Extracted source text: {len(source):,} characters")
    candidates = extract_candidates(source, min_frequency=min_frequency)
    candidates = candidates[:max_candidates]
    print(f"Found {len(candidates)} normalized terminology candidates.")

    raw_path = output_dir / "candidates.json"
    _write_json(raw_path, [item.to_dict() for item in candidates])

    if no_ai:
        analyzed = []
        for candidate in candidates:
            item = candidate.to_dict()
            item.update({
                "classification": "unclassified",
                "category": "unclassified",
                "definition": "",
                "ambiguity": "",
                "suggested_translation": "",
                "confidence": 0.0,
                "approved_translation": "",
                "status": "pending",
            })
            analyzed.append(item)
    else:
        analyzer = GlossaryAnalyzer(article=article)
        analyzed = analyzer.analyze(
            [item.to_dict() for item in candidates],
            batch_size=batch_size,
        )

    analyzed_path = output_dir / "review.json"
    _write_json(analyzed_path, analyzed)
    review_csv = output_dir / "review.csv"
    _write_review_csv(review_csv, analyzed)
    approved_path = output_dir / "glossary.json"
    _write_approved_glossary(approved_path, analyzed)

    print("\nGlossary candidate generation completed.")
    print(f"Raw candidates: {raw_path}")
    print(f"Review JSON:    {analyzed_path}")
    print(f"Review CSV:     {review_csv}")
    print(f"Approved JSON:  {approved_path}")
    if no_ai:
        print("\nFill in translations and approve review rows manually.")
    else:
        print("\nHigh-confidence, unambiguous AI suggestions are auto-approved.")
    print("Review pending rows, then run import-approved to update glossary.json.")
    return analyzed


def import_approved_terms(review_path: Path, output_path: Path) -> None:
    """Import approved translations and their observed variants into JSON.

    AI recommendations are accepted automatically only when they are
    high-confidence, unambiguous terminology with a suggested translation.
    """
    if not review_path.is_file():
        raise FileNotFoundError(review_path)

    if review_path.suffix.lower() == ".csv":
        with review_path.open("r", encoding="utf-8-sig", newline="") as source:
            rows = list(csv.DictReader(source))
    else:
        rows = json.loads(review_path.read_text(encoding="utf-8"))

    glossary = {}
    for row in rows:
        status = str(row.get("status", "")).strip().lower()
        recommended_status = str(row.get("recommended_status", "")).strip().lower()
        classification = str(row.get("classification", "")).strip().lower()
        try:
            confidence = float(row.get("confidence", 0.0) or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        ambiguity = str(row.get("ambiguity", "") or "").strip()
        auto_approved = (
            recommended_status == "approved"
            and classification in {"specialized", "proper_name"}
            and confidence >= AUTO_APPROVE_CONFIDENCE
            and not ambiguity
        )
        if status != "approved" and not auto_approved:
            continue
        term = str(row.get("term", "")).strip()
        translation = str(
            row.get("approved_translation", "")
            or (row.get("suggested_translation", "") if auto_approved else "")
        ).strip()
        if term and translation:
            glossary[term] = translation
            # Add observed surface variants to the simple runtime glossary.
            variants = row.get("variants", "")
            if isinstance(variants, list):
                variant_items = variants
            else:
                variant_items = str(variants).split("||")
            for variant in variant_items:
                variant = str(variant).strip()
                if variant:
                    glossary[variant] = translation

    _write_json(output_path, glossary)
    print(f"Imported {len(glossary)} approved term forms into {output_path}")


def main() -> None:
    """Parse glossary-build/import commands and execute the chosen operation."""
    parser = argparse.ArgumentParser(
        description="Build and review a terminology glossary from a PDF or HTML article."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser("build", help="Extract and analyze terminology.")
    build.add_argument("pdf", type=Path)
    build.add_argument(
        "--output-dir", type=Path,
        default=PROJECT_ROOT / "data" / "glossary",
    )
    build.add_argument("--min-frequency", type=int, default=2)
    build.add_argument("--max-candidates", type=int, default=300)
    build.add_argument("--batch-size", type=int, default=35)
    build.add_argument("--no-ai", action="store_true")
    build.add_argument("--refresh-extraction", action="store_true")

    build_url = subparsers.add_parser(
        "build-url", help="Fetch an HTML article and analyze terminology."
    )
    build_url.add_argument("url", help="Public HTTP or HTTPS article URL")
    build_url.add_argument(
        "--output-dir", type=Path,
        default=PROJECT_ROOT / "data" / "glossary",
    )
    build_url.add_argument("--min-frequency", type=int, default=2)
    build_url.add_argument("--max-candidates", type=int, default=300)
    build_url.add_argument("--batch-size", type=int, default=35)
    build_url.add_argument("--no-ai", action="store_true")

    approve = subparsers.add_parser(
        "import-approved",
        help="Import approved terms from review.csv or review.json.",
    )
    approve.add_argument("review_file", type=Path)
    approve.add_argument("--output", type=Path, default=PROJECT_ROOT / "glossary.json")

    args = parser.parse_args()
    if args.command == "build":
        build_glossary(
            args.pdf,
            output_dir=args.output_dir,
            min_frequency=args.min_frequency,
            max_candidates=args.max_candidates,
            batch_size=args.batch_size,
            no_ai=args.no_ai,
            refresh_extraction=args.refresh_extraction,
        )
    elif args.command == "build-url":
        build_article_glossary(
            args.url,
            output_dir=args.output_dir,
            min_frequency=args.min_frequency,
            max_candidates=args.max_candidates,
            batch_size=args.batch_size,
            no_ai=args.no_ai,
        )
    elif args.command == "import-approved":
        import_approved_terms(args.review_file, args.output)


if __name__ == "__main__":
    main()
