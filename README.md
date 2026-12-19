# Local Book Translator v2

Local Book Translator translates English PDF books and public HTML articles into Persian. For PDFs, it extracts supported figures and preserves image positions as text anchor markers.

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

Run the examples below from the project root with the virtual environment
activated. They use Windows PowerShell; replace `.\input\book.pdf` with your
own PDF path.

Create an `input` directory and put the source PDF inside it:

```text
input/
  book.pdf
```

Translate the entire PDF:

```powershell
book-translator translate .\input\book.pdf
```

Translate an article from a public web page:

```powershell
book-translator translate-url https://www.anthropic.com/research/building-effective-agents
```

The command extracts the article's readable text, translates it using the
configured API and glossary, and writes a Persian HTML file and PDF under
`output/`. Supported article images are downloaded locally for the output and
linked text remains clickable in the HTML and PDF. Use `--output` to choose a
different PDF path or `--force` to translate it again instead of reusing
cached chunks:

```powershell
book-translator translate-url https://example.com/article --output .\output\article-fa.pdf --force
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

## Glossary

The glossary is optional. Translation reads `glossary.json` in the project
root; if it is missing, translation proceeds without glossary terms. Creating
a glossary and translating are separate steps. For example, to build a glossary
and then translate pages 201 through 300:

```powershell
python -m book_translator.glossary_builder build .\input\book.pdf
python -m book_translator.glossary_builder import-approved .\data\glossary\review.csv
book-translator translate .\input\book.pdf --from-page 201 --to-page 300
```

For an HTML article, build the same review files, review and import them, then
translate the URL:

```powershell
python -m book_translator.glossary_builder build-url https://www.anthropic.com/research/building-effective-agents
python -m book_translator.glossary_builder import-approved .\data\glossary\review.csv
book-translator translate-url https://www.anthropic.com/research/building-effective-agents
```

`build-url` fetches the article again on every run. It accepts `--output-dir`,
`--min-frequency`, `--max-candidates`, `--batch-size` and `--no-ai`. With
`--no-ai`, review rows have no suggested translations and must be completed
and approved manually. Importing replaces the existing root `glossary.json`;
save a copy first if needed. Rebuilding replaces the review files too.

### Build candidates

The PDF builder extracts text from the **entire PDF**, not just the page range to
be translated. The PDF and URL builders find and rank English candidate phrases and technical
single words, records observed variants and up to three snippets of source
context, and sends candidates to the configured model for classification and
suggested Persian translations. These suggestions depend on the model and
should be checked for quality. Both the builder's AI analysis and the separate
reviewer use the configured API key and model. The PDF builder and separate
reviewer use prompts tailored to the book *AI Engineering*; the URL builder
uses an article-oriented prompt.

The default build creates:

| File | Contents |
| --- | --- |
| `data/glossary/candidates.json` | Extracted terms, frequencies, variants and contexts |
| `data/glossary/review.json` | Candidate analysis and review fields |
| `data/glossary/review.csv` | Spreadsheet-editable review rows |
| `data/glossary/glossary.json` | Approved canonical terms from the build; not the runtime glossary |

Building again replaces these files, including any manual edits. Save a copy
first if needed. Extracted source text is cached under `data/extracted/` and
reused when the PDF fingerprint matches.

Build options:

| Option | Default | Description |
| --- | --- | --- |
| `--output-dir PATH` | `data/glossary` | Directory for build files |
| `--min-frequency N` | `2` | Minimum occurrences for non-acronyms; acronyms may appear once |
| `--max-candidates N` | `300` | Maximum number of ranked candidates to analyze |
| `--batch-size N` | `35` | Number of candidates per AI analysis batch |
| `--no-ai` | off | Extract candidates without API analysis; rows remain pending with no suggested translation |
| `--refresh-extraction` | off | Re-extract the PDF instead of using the source-text cache |

For example:

```powershell
python -m book_translator.glossary_builder build .\input\book.pdf --max-candidates 500 --min-frequency 3
python -m book_translator.glossary_builder build .\input\book.pdf --no-ai --output-dir .\data\manual-glossary
```

### Approve and import terms

For the current builder, AI suggestions classified as specialized terms or
proper names are automatically approved when confidence is at least 0.75,
there is no reported ambiguity, and a translation is available. The approved
translation is filled automatically. Other specialized terms remain `pending`;
general terms are `excluded`. With `--no-ai`, all rows are pending.

To approve a row manually, open `data/glossary/review.csv` in a spreadsheet
editor, set `status` to `approved`, and fill `approved_translation` with the
desired translation. Copy or adjust `suggested_translation` if appropriate.
Setting `status` alone does not supply a translation. Save as UTF-8 CSV and
keep the column headers. For example:

| term | suggested_translation | approved_translation | status |
| --- | --- | --- | --- |
| prompt engineering | مهندسی پرامپت | مهندسی پرامپت | approved |

Import the edited or automatically approved rows:

```powershell
python -m book_translator.glossary_builder import-approved .\data\glossary\review.csv
```

The importer accepts CSV or JSON review rows and writes the project-root
`glossary.json` by default, including observed variants. It **replaces**, rather
than merges with, any existing output; if nothing qualifies, it writes `{}`.
The build's `data/glossary/glossary.json` is not used automatically. To write
to another path, use `--output`; translation still reads only the root file:

```powershell
python -m book_translator.glossary_builder import-approved .\data\glossary\review.json --output .\output\glossary.json
```

The runtime glossary is a JSON object mapping English source terms to Persian
translations. For each translation chunk, the app selects matching terms
case-insensitively at word boundaries, preferring longer overlapping matches,
and supplies them to the model as instructions. It does not mechanically
replace words or guarantee that the model follows each instruction.

### Optional: separate AI review

The standalone reviewer can review candidate rows in JSON, CSV, XLSX or XLSM
format. Excel input and XLSX output require `openpyxl`:

```powershell
python -m pip install openpyxl
python -m book_translator.glossary_review .\data\glossary\candidates.json --output-dir .\data\glossary-review --batch-size 25
python -m book_translator.glossary_builder import-approved .\data\glossary-review\review.csv
```

`--output-dir` defaults to `data/glossary-review` and `--batch-size` to 25.
The reviewer writes `review.json`, `review.csv`, an XLSX file when `openpyxl`
is installed, and a checkpoint so interrupted work can resume. Reuse the same
input, model, output directory **and batch size** when resuming.

The reviewer emits `recommended_status`, which is distinct from the manual
`status` field. The importer accepts a recommendation of `approved` when the
row is specialized or a proper name, has confidence of at least 0.75, has no
ambiguity, and has a translation in `approved_translation` or
`suggested_translation`; an explicit approved translation takes precedence.
To manually approve other rows, set `status=approved` and
fill `approved_translation`. To exclude a row with an `approved`
recommendation, change `recommended_status` as well as `status`: the importer
otherwise accepts that recommendation even when `status` is `excluded` or
`pending`. Import the CSV or JSON output, not the XLSX file.

### Command help

For all supported options:

```powershell
book-translator --help
book-translator translate --help
python -m book_translator.glossary_builder --help
python -m book_translator.glossary_builder build --help
python -m book_translator.glossary_builder build-url --help
python -m book_translator.glossary_builder import-approved --help
python -m book_translator.glossary_review --help
```

## Cache and Force Mode

Translations are cached in:

```text
data/translations.sqlite3
```

The cache identity uses the PDF's SHA-256 digest and selected page range, or
the normalized URL for an HTML article, together with a sequential chunk index.
For PDFs, the page-range suffix can look like `pages=30` or `range=20:30`.

The normalized source text for each chunk is stored alongside the translation
and invalidates that chunk's cached translation when extraction or
normalization changes it.

Running the same command again reuses translations when the PDF or article URL
and extracted chunk source text are unchanged. If a chunk's source text changes,
only that chunk's cached translation is invalidated.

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
- Web article extraction uses the page's static HTML and may not include text rendered only by JavaScript or content behind a login.
- Cache reuse does not include the API model or glossary as part of its key. A changed model or glossary can require `--force`.
- Test a small representative page range before translating the complete document.
