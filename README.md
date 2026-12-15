# Local Book Translator v2

Local Book Translator translates English PDF books into Persian while extracting supported figures and preserving image positions as text anchor markers.

The project uses:

- [Docling](https://github.com/docling-project/docling) to extract PDF text and images.
- A GapGPT-compatible chat-completions API to translate text.
- SQLite to cache translations.
- Chrome, Chromium, or Microsoft Edge to generate the final PDF.

## Requirements

- Python 3.12 or later
- A Google Chrome, Chromium, or Microsoft Edge executable
- A GapGPT-compatible API key
- A Persian-capable font for the PDF (optional, but recommended)

## Installation

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e .
Copy-Item .env.example .env
```

For an open-ended range starting on page 2 or later, install `pypdf` because the project uses it to determine the final PDF page number:

```powershell
pip install pypdf
```

`pypdf` is not required for a full-document extraction or a closed page range.

## Configuration

Set your API credentials in `.env`:

```dotenv
GAPGPT_API_KEY=your_api_key
GAPGPT_BASE_URL=https://api.gapgpt.ir/v1
GAPGPT_MODEL=gapgpt-deepseek-v4.1-flash
```

- `GAPGPT_API_KEY` is required.
- `GAPGPT_BASE_URL` is optional and defaults to `https://api.gapgpt.ir/v1`.
- `GAPGPT_MODEL` is optional and has a built-in default.

To use a Chrome or Edge executable outside the directories detected automatically, set:

```dotenv
CHROME_PATH=/absolute/path/to/chrome
```

Place an optional Persian font at:

```text
fonts/Vazirmatn-Regular.ttf
```

If the font is missing, PDF generation warns about it and uses the browser's fallback Persian fonts.

## Usage

Create an `input` directory and put the source PDF inside it:

```text
input/
  book.pdf
```

Translate the entire PDF:

```powershell
book-translator translate .\input\book.pdf
```

Translate a closed, inclusive page range:

```powershell
book-translator translate .\input\book.pdf --from-page 20 --to-page 30
```

Page numbers are 1-based. `--from-page` defaults to 1 and `--to-page` defaults to the end of the PDF.

Translate from a page through the end of the PDF:

```powershell
book-translator translate .\input\book.pdf --from-page 20
```

This open-ended form requires `pypdf` when `--from-page` is greater than 1.

For backward compatibility, `--max-pages N` translates pages 1 through N:

```powershell
book-translator translate .\input\book.pdf --max-pages 25
```

Do not combine `--max-pages` with `--from-page` or `--to-page`.

Choose a custom PDF output path:

```powershell
book-translator translate .\input\book.pdf --from-page 20 --to-page 30 --output .\output\selected-pages.pdf
```

## Cache and Force Mode

Translations are cached in:

```text
data/translations.sqlite3
```

The cache identity combines:

- A SHA-256 digest of the PDF file bytes.
- A range suffix such as `pages=30` or `range=20:30`.
- A sequential chunk index.

The normalized source text for each chunk is stored alongside the translation and invalidates that chunk's cached translation when extraction or normalization changes it.

Running the same command again reuses translations when the PDF bytes, page range, and extracted chunk source text are unchanged. If a chunk's source text changes, only that chunk's cached translation is invalidated.

Use `--force` to clear cached translations for the selected range and translate them again:

```powershell
book-translator translate .\input\book.pdf --from-page 20 --to-page 30 --force
```

`--force` does not delete extracted images or clear other ranges or documents.

## Output

The default output for a full PDF is:

```text
output/<source-name>-fa.pdf
```

The default output for a page range is:

```text
output/<source-name>-pages-<from>-<to-or-end>-fa.pdf
```

Every PDF run also writes a companion HTML file beside the PDF output. For example:

```text
output/book-pages-20-30-fa.pdf
output/book-pages-20-30-fa.html
```

The HTML file is useful for inspecting text and image placement before or instead of viewing the PDF.

Extracted images are saved under:

```text
data/images/<document-id>/
```

Each image directory contains the extracted PNG files and `manifest.json`. Image positions are represented in extracted Markdown with tokens such as `[[[IMAGE_000001]]]`. The translation prompt instructs the model to preserve these tokens exactly, but marker preservation is not mechanically validated.

## PDF Rendering

PDF output is rebuilt from generated HTML. It does not preserve the original PDF layout.

Chrome or Edge is discovered automatically, or it can be selected explicitly with `CHROME_PATH`. PDF rendering fails if no supported browser is available or if the browser process cannot create the PDF.

## Current Limitations

- Tables, equations, footnotes, and complex layouts may need manual validation.
- Docling picture extraction depends on the PDF structure and available picture items.
- Extracted images are placed only where the model retains a corresponding image token.
- Missing image files are shown as placeholders in HTML/PDF.
- The project does not preserve the original page layout or page numbering inside the rebuilt document.
- Cache reuse does not include the API model or glossary as part of its key. A changed model or glossary can require `--force`.
- Test a small representative page range before translating the complete document.
