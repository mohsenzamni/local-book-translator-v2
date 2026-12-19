# Agent Guide

## Project overview

Local Book Translator is a Python 3.12+ command-line application that extracts
text and pictures from English PDF books or readable text from public HTML
articles, translates text into Persian through a GapGPT-compatible
chat-completions API, caches translations in SQLite, and generates a
right-to-left HTML document and PDF using Chrome or Edge.

The project also provides separate glossary candidate extraction, AI review,
and import tools. They are utility modules and are not part of the main
`book-translator` command.

## Repository map

- `src/book_translator/cli.py`: `book-translator` command-line interface.
- `pipeline.py`: coordinates extraction, normalization, chunking, cache reuse,
  translation, quality warnings, and output generation.
- `parser.py`: extracts PDF Markdown and pictures using Docling, then replaces
  picture placeholders with stable image markers.
- `article_parser.py`: fetches public HTML pages and extracts readable article
  content, following only redirects to public hosts.
- `normalizer.py`, `chunker.py`, `models.py`: prepare source text and represent
  context-aware translation chunks.
- `translator.py`, `glossary.py`, `config.py`: API configuration, glossary
  matching, and translation requests.
- `storage.py`: SQLite persistence keyed by document and chunk index.
- `qa.py`: heuristic warnings for possibly incomplete or structurally changed
  translations; these warnings do not block output creation.
- `pdf_writer.py`: converts translated Markdown to RTL HTML, restores image
  markers, and asks a local Chrome/Edge executable to print the PDF.
- `glossary_extractor.py`, `glossary_analyzer.py`, `glossary_builder.py`,
  `glossary_review.py`: independent glossary extraction and review utilities.
- `tests/`: focused tests for chunking and text normalization.
- `input/`, `output/`, `data/`, `logs/`, `fonts/`: runtime assets and generated
  artifacts. Do not commit generated books, databases, API responses, or
  credentials.

## Main translation flow

1. `cli.py` parses PDF translation options or a public article URL.
2. `pipeline.py` identifies PDFs by content and page range, and articles by
   normalized URL. Docling extracts PDF Markdown and image assets;
   `article_parser.py` extracts article text from public HTML.
3. Extracted text is normalized and split into bounded chunks. Each chunk may
   include a trailing slice of the prior chunk as context; context is sent to
   the model but should not be translated.
4. SQLite reuses translations for unchanged source chunks. Changed chunks are
   invalidated; chunks removed from the current extraction are deleted.
   `--force` clears translations for only the selected document/range.
5. Missing translations are requested from the configured API, checked for
   basic structural issues, and cached.
6. `pdf_writer.py` turns translated Markdown into HTML, places available images
   at retained markers, writes a companion `.html` file, then prints the PDF
   using Chrome/Edge. The original PDF layout is not retained.

The cache key includes the PDF bytes and page range, while source text is
compared per chunk. The configured API model and glossary are not part of the
cache identity; force a translation when those inputs change.

## Configuration and local setup

Create a Python 3.12+ virtual environment, install the project, and copy
`.env.example` to `.env`:

```sh
python -m venv .venv
python -m pip install -e .
```

Set `GAPGPT_API_KEY`; `GAPGPT_BASE_URL` and `GAPGPT_MODEL` have defaults.
`CHROME_PATH` optionally selects a browser executable. A Persian font may be
placed at `fonts/Vazirmatn-Regular.ttf`. Never add real API keys to the
repository.

## Useful commands

```sh
book-translator translate input/book.pdf
book-translator translate input/book.pdf --from-page 20 --to-page 30
pytest
```

An open-ended range starting after page 1 requires the optional `pypdf`
package. The glossary utilities can be run as modules, for example:

```sh
python -m book_translator.glossary_builder build input/book.pdf --no-ai
python -m book_translator.glossary_review data/glossary/candidates.json
```

Glossary AI operations use the same API credentials as translation. Review
generated terminology and approve terms before using them as a runtime
glossary.

## Implementation and review guidance

- Keep changes focused and preserve the existing CLI and cache behavior unless
  a requested change explicitly alters them.
- Page ranges are inclusive and 1-based. Keep validation consistent between
  the CLI, pipeline, and parser.
- Preserve image marker spelling and identity across extraction, prompting,
  and rendering. Some translated markers may be lost by the model; this is
  currently warned about rather than repaired.
- Keep cache database operations parameterized and preserve source-text based
  invalidation.
- Use comments and docstrings to explain responsibilities, invariants, and
  non-obvious reasons. Do not add comments that only paraphrase the next line.
- Keep credentials and generated book content out of source control.
- Add focused tests for behavior changes in the existing `tests/` suite.

## Known limitations

- Translation completeness and preservation of image anchors are not
  mechanically guaranteed; QA checks emit warnings only.
- Docling may not extract every figure or complex PDF structure.
- Output is rebuilt from HTML and does not preserve the source layout.
- Glossary and model changes do not invalidate cached translations by
  themselves.
- The test suite is small and currently focuses on chunking and normalization.
