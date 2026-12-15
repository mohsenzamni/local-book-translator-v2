# Local Book Translator v2

A personal English-to-Persian technical PDF translation tool.

## Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e .
Copy-Item .env.example .env
```

Set GAPGPT_API_KEY in `.env`.

Put a Persian-capable font at:

`fonts/Vazirmatn-Regular.ttf`

Run:

```powershell
book-translator translate .\input\book.pdf
```

## Current limitations

- Docling parses the PDF into Markdown.
- The output PDF is rebuilt; it does not preserve the original page layout.
- Tables, equations, footnotes and complex layouts need validation.
- Test a small representative document before translating a whole book.
