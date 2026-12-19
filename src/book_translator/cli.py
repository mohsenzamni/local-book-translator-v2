"""Command-line entry point for translating PDF books."""

from __future__ import annotations

import argparse
from pathlib import Path

from book_translator.config import OUTPUT_DIR, ensure_directories


def build_parser() -> argparse.ArgumentParser:
    """Define the supported translation command and its options."""
    parser = argparse.ArgumentParser(
        prog="book-translator",
        description="Translate PDF books and HTML articles into Persian.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    translate = commands.add_parser("translate", help="Translate a PDF or page range.")
    translate.add_argument("pdf", type=Path, help="Input PDF file")
    translate.add_argument(
        "--from-page", type=int, default=1,
        help="First PDF page to translate (1-based, inclusive).",
    )
    translate.add_argument(
        "--to-page", type=int, default=None,
        help="Last PDF page to translate (1-based, inclusive). Omit for end of file.",
    )
    translate.add_argument(
        "--max-pages", type=int, default=None,
        help="Backward-compatible alias for translating pages 1 through N.",
    )
    translate.add_argument(
        "-o", "--output", type=Path, default=None,
        help=f"Output PDF path (default: {OUTPUT_DIR}).",
    )
    translate.add_argument(
        "--force", action="store_true",
        help="Retranslate this selected range, ignoring cached translations.",
    )

    translate_url = commands.add_parser(
        "translate-url",
        help="Fetch and translate an HTML article URL into Persian.",
    )
    translate_url.add_argument("url", help="Public HTTP or HTTPS article URL")
    translate_url.add_argument(
        "-o", "--output", type=Path, default=None,
        help=f"Output PDF path (default: {OUTPUT_DIR}).",
    )
    translate_url.add_argument(
        "--force", action="store_true",
        help="Retranslate the article, ignoring cached translations.",
    )
    return parser


def main() -> None:
    """Parse command-line arguments and start the requested operation."""
    args = build_parser().parse_args()
    ensure_directories()

    if args.command == "translate":
        from book_translator.pipeline import translate_pdf

        translate_pdf(
            pdf_path=args.pdf,
            output_path=args.output,
            from_page=args.from_page,
            to_page=args.to_page,
            max_pages=args.max_pages,
            force=args.force,
        )
    elif args.command == "translate-url":
        from book_translator.pipeline import translate_article_url

        translate_article_url(
            url=args.url,
            output_path=args.output,
            force=args.force,
        )


if __name__ == "__main__":
    main()
