import csv
import json
import sys
import types

import pytest

from book_translator import article_parser, glossary_analyzer, glossary_builder


def test_build_article_glossary_and_import_approved(monkeypatch, tmp_path):
    urls = []

    def fetch(url):
        urls.append(url)
        return article_parser.HtmlArticle(
            title="Agents",
            markdown="Agent workflows use language models. Agent workflows use language models.",
            url=url,
        )

    monkeypatch.setattr(article_parser, "fetch_article", fetch)
    review_dir = tmp_path / "review"
    glossary_builder.build_article_glossary(
        "https://example.com/article", output_dir=review_dir, no_ai=True
    )

    assert urls == ["https://example.com/article"]
    candidates = json.loads((review_dir / "candidates.json").read_text())
    assert any(item["term"].lower() == "agent workflow" for item in candidates)
    assert json.loads((review_dir / "glossary.json").read_text()) == {}
    with (review_dir / "review.csv").open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        fieldnames = reader.fieldnames
        rows = list(reader)
    row = next(item for item in rows if item["term"].lower() == "agent workflow")
    row["status"] = "approved"
    row["approved_translation"] = "گردش کار عامل"
    with (review_dir / "review.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    runtime_glossary = tmp_path / "glossary.json"
    glossary_builder.import_approved_terms(review_dir / "review.csv", runtime_glossary)
    assert json.loads(runtime_glossary.read_text())["Agent workflow"] == "گردش کار عامل"


def test_article_analysis_uses_article_prompt(monkeypatch, tmp_path):
    monkeypatch.setattr(
        article_parser, "fetch_article",
        lambda url: article_parser.HtmlArticle("Title", "API API", url),
    )
    calls = []

    class FakeAnalyzer:
        def __init__(self, *, article=False):
            calls.append(article)

        def analyze(self, candidates, *, batch_size):
            return [
                {**candidate, "status": "approved", "approved_translation": "API"}
                for candidate in candidates
            ]

    monkeypatch.setattr(glossary_builder, "GlossaryAnalyzer", FakeAnalyzer)
    glossary_builder.build_article_glossary("https://example.com/a", output_dir=tmp_path)
    assert calls == [True]
    assert json.loads((tmp_path / "glossary.json").read_text())["API"] == "API"


def test_analyzer_prompt_uses_correct_source_context(monkeypatch):
    monkeypatch.setattr(glossary_analyzer, "API_KEY", "test-key")
    article_analyzer = glossary_analyzer.GlossaryAnalyzer(article=True)
    book_analyzer = glossary_analyzer.GlossaryAnalyzer()
    assert "a technical article" in article_analyzer.system_prompt
    assert "the book AI Engineering" in book_analyzer.system_prompt


def test_build_url_cli_dispatches_options(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        glossary_builder, "build_article_glossary",
        lambda url, **kwargs: calls.append((url, kwargs)),
    )
    monkeypatch.setattr(
        sys, "argv",
        ["glossary_builder", "build-url", "https://example.com/a",
         "--output-dir", str(tmp_path), "--min-frequency", "1", "--no-ai"],
    )
    glossary_builder.main()
    assert calls[0][0] == "https://example.com/a"
    assert calls[0][1]["output_dir"] == tmp_path
    assert calls[0][1]["min_frequency"] == 1
    assert calls[0][1]["no_ai"] is True


def test_failed_fetch_does_not_replace_review(monkeypatch, tmp_path):
    review = tmp_path / "review.csv"
    review.write_text("existing review")

    def fail(_url):
        raise RuntimeError("fetch failed")

    monkeypatch.setattr(article_parser, "fetch_article", fail)
    with pytest.raises(RuntimeError, match="fetch failed"):
        glossary_builder.build_article_glossary(
            "https://example.com/a", output_dir=tmp_path, no_ai=True
        )
    assert review.read_text() == "existing review"


def test_pdf_build_reuses_existing_extraction_cache(monkeypatch, tmp_path):
    source_pdf = tmp_path / "book.pdf"
    source_pdf.write_bytes(b"pdf contents")
    calls = []

    def extract(path):
        calls.append(path)
        return "Agent workflows use language models. Agent workflows use language models."

    monkeypatch.setattr(glossary_builder, "DATA_DIR", tmp_path / "data")
    monkeypatch.setitem(
        sys.modules, "book_translator.parser",
        types.SimpleNamespace(extract_document_markdown=extract),
    )
    for _ in range(2):
        glossary_builder.build_glossary(
            source_pdf, output_dir=tmp_path / "review", no_ai=True
        )
    assert calls == [source_pdf]
