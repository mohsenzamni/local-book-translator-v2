"""Review glossary candidates in resumable batches and export review sheets."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import requests

from book_translator.config import API_KEY, BASE_URL, MODEL, MAX_RETRIES, REQUEST_TIMEOUT_SECONDS

_SYSTEM_PROMPT = r'''
You are a senior terminology editor for a complete Persian translation of
Chip Huyen's technical book AI Engineering. Review glossary candidates, not
sentences in isolation. The glossary is for stable technical concepts and
proper names, not a general English-Persian dictionary.

For EVERY input row, return exactly one result with the exact same `term`.
Never omit, merge, rename, reorder, or invent candidates. `variants` are
observed surface forms of this same term; they are not separate rows.
Use the supplied contexts, definition, category, frequency, and variants.
Frequency alone never makes a term specialized.

Choose classification:
- specialized: a stable technical term, method, architecture, metric,
  capability, model/data concept, or domain-specific phrase.
- proper_name: a named person, product, organization, dataset, model, book,
  framework, or established acronym/name.
- general: ordinary language, incomplete fragments, generic words, or phrases
  that should be translated naturally from context rather than forced into a glossary.

Choose recommended_status:
- approved: classification is specialized/proper_name, the term is complete,
  context supports the interpretation, and suggested_translation is usable.
- excluded: classification is general, or the candidate is a fragment/noise,
  duplicated non-term, or unsuitable for a terminology glossary.
- pending: meaning is ambiguous, context is insufficient, translation needs
  human judgment, or confidence is below 0.75.

Persian terminology policy:
- Prefer fluent, established Persian technical equivalents; preserve standard
  acronyms and proper names where appropriate, adding a Persian definition.
- Keep distinct concepts distinct (e.g. synthetic data vs. data synthesis;
  FLOP vs. FLOPS; model weights vs. model parameters).
- Do not use a context-dependent word as a global replacement.
- Prefer complete multiword terms over incomplete fragments.
- Do not infer missing words in fragments.
- Preserve product/book/person/organization names in their recognized form.
- For ambiguous terms, explain the ambiguity in Persian and recommend pending.
- Do not treat `application` as a single global translation; inspect its phrase
  and context. `AI application` means «اپلیکیشن هوش مصنوعی», while `application
  of AI` means «کاربرد هوش مصنوعی».
- Keep `SQL` as SQL and explain it in Persian.
- Use «ریزتنظیم» for fine-tuning/finetuning.
- Use «محاسبات هنگام استنتاج» for Test Time Compute.
- Keep definitions concise, accurate, and supported by the supplied contexts.

Return ONLY valid JSON with this exact shape:
{
  "terms": [
    {
      "term": "exact input term",
      "classification": "specialized|proper_name|general",
      "category": "short Persian category",
      "definition": "concise Persian definition; empty for general",
      "ambiguity": "Persian note or empty string",
      "suggested_translation": "Persian equivalent or preserved proper name",
      "confidence": 0.0,
      "recommended_status": "approved|excluded|pending",
      "reason": "short Persian explanation for the status"
    }
  ]
}
Do not include markdown fences or commentary.
'''.strip()


def _atomic_json(path: Path, payload: Any) -> None:
    """Persist JSON by replacing the destination only after a full write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _parse_list(value: Any) -> list[str]:
    """Normalize list-like JSON and delimited spreadsheet cell values."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    text = str(value).strip()
    if not text:
        return []
    separator = " || " if " || " in text else "|"
    return [part.strip() for part in text.split(separator) if part.strip()]


def _read_input(path: Path) -> list[dict[str, Any]]:
    """Read candidate rows from JSON, CSV, or supported Excel workbooks."""
    suffix = path.suffix.lower()
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            data = data.get("terms", data.get("candidates", data.get("rows", [])))
        if not isinstance(data, list):
            raise ValueError("JSON input must be a list or contain terms/candidates/rows.")
        rows = data
    elif suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    elif suffix in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise RuntimeError("Install Excel support with: pip install openpyxl") from exc
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        values = ws.iter_rows(values_only=True)
        headers = [str(v).strip() if v is not None else "" for v in next(values)]
        rows = [dict(zip(headers, row)) for row in values if any(v is not None for v in row)]
        wb.close()
    else:
        raise ValueError("Supported inputs: .xlsx, .xlsm, .csv, .json")

    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(rows, start=2):
        row = dict(raw)
        term = str(row.get("term", "") or "").strip()
        if not term:
            continue
        key = term.casefold()
        if key in seen:
            raise ValueError(f"Duplicate term in input (case-insensitive): {term!r} (row {index})")
        seen.add(key)
        row["term"] = term
        row["variants"] = _parse_list(row.get("variants"))
        row["contexts"] = _parse_list(row.get("contexts"))
        normalized.append(row)
    if not normalized:
        raise ValueError("No rows with a non-empty 'term' column were found.")
    return normalized


def _extract_json(content: str) -> dict[str, Any]:
    """Extract a JSON object from the model's response text."""
    content = content.strip()
    if content.startswith("```"):
        content = content.split("\n", 1)[-1]
        if content.endswith("```"):
            content = content[:-3]
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("API response did not contain a JSON object.")
    obj = json.loads(content[start:end + 1])
    if not isinstance(obj, dict) or not isinstance(obj.get("terms"), list):
        raise ValueError("API JSON must contain a terms array.")
    return obj


class ApiReviewer:
    """Validate and enrich glossary candidates through the configured API."""

    def __init__(self) -> None:
        """Validate API credentials and prepare a reusable HTTP session."""
        if not API_KEY:
            raise RuntimeError("GAPGPT_API_KEY is missing from .env")
        self.endpoint = f"{BASE_URL.rstrip('/')}/chat/completions"
        self.session = requests.Session()

    def review_batch(self, batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Review one batch and enforce one valid model result per input term."""
        payload = {
            "model": MODEL,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": "Review every candidate below. Return one result per input row, with no omissions.\n\n" + json.dumps(batch, ensure_ascii=False)},
            ],
        }
        headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
        last_error: Exception | None = None
        for attempt in range(MAX_RETRIES):
            try:
                response = self.session.post(self.endpoint, headers=headers, json=payload, timeout=REQUEST_TIMEOUT_SECONDS)
                response.raise_for_status()
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                returned = _extract_json(content)["terms"]
                by_term = {str(x.get("term", "")).casefold(): x for x in returned if isinstance(x, dict)}
                expected = {str(x["term"]).casefold() for x in batch}
                missing = expected - set(by_term)
                extra = set(by_term) - expected
                if missing or extra:
                    raise ValueError(f"API row mismatch; missing={sorted(missing)}, extra={sorted(extra)}")
                result = []
                for candidate in batch:
                    item = by_term[candidate["term"].casefold()]
                    classification = str(item.get("classification", "")).strip().lower()
                    status = str(item.get("recommended_status", "")).strip().lower()
                    if classification not in {"specialized", "proper_name", "general"}:
                        raise ValueError(f"Invalid classification for {candidate['term']}")
                    if status not in {"approved", "excluded", "pending"}:
                        raise ValueError(f"Invalid recommended_status for {candidate['term']}")
                    confidence = float(item.get("confidence", 0.0))
                    confidence = max(0.0, min(1.0, confidence))
                    translation = str(item.get("suggested_translation", "") or "").strip()
                    definition = str(item.get("definition", "") or "").strip()
                    ambiguity = str(item.get("ambiguity", "") or "").strip()
                    # Deterministic safety rules: uncertain specialized terms are not auto-approved.
                    if classification == "general":
                        status, translation, definition = "excluded", "", ""
                    elif confidence < 0.75 or ambiguity or not translation:
                        status = "pending"
                    elif classification in {"specialized", "proper_name"} and status == "excluded":
                        status = "pending"
                    result.append({
                        **candidate,
                        "classification": classification,
                        "category": str(item.get("category", "")),
                        "definition": definition,
                        "ambiguity": ambiguity,
                        "suggested_translation": translation,
                        "confidence": confidence,
                        "recommended_status": status,
                        "review_reason": str(item.get("reason", "") or "").strip(),
                    })
                return result
            except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as exc:
                last_error = exc
                if attempt + 1 < MAX_RETRIES:
                    time.sleep(2 ** attempt)
        raise RuntimeError(f"Glossary review failed after retries: {last_error}") from last_error


def _write_outputs(out_dir: Path, rows: list[dict[str, Any]]) -> None:
    """Write review data as JSON and CSV, plus XLSX when openpyxl is installed."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_rows = []
    for row in rows:
        item = dict(row)
        item["variants"] = _parse_list(item.get("variants"))
        item["contexts"] = _parse_list(item.get("contexts"))
        json_rows.append(item)
    _atomic_json(out_dir / "review.json", json_rows)

    fields = list(dict.fromkeys(k for row in rows for k in row.keys()))
    csv_path = out_dir / "review.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: " || ".join(_parse_list(v)) if k in {"variants", "contexts"} else v for k, v in row.items()})

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("openpyxl not installed; CSV and JSON were written, but not XLSX.")
        return
    wb = Workbook()
    ws = wb.active
    ws.title = "Glossary Review"
    ws.append(fields)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="365F91")
    for row in rows:
        ws.append([" || ".join(_parse_list(row.get(k))) if k in {"variants", "contexts"} else row.get(k, "") for k in fields])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for column in ws.columns:
        letter = get_column_letter(column[0].column)
        max_len = min(max(len(str(c.value or "")) for c in column) + 2, 55)
        ws.column_dimensions[letter].width = max(12, max_len)
    wb.save(out_dir / "review.xlsx")


def review_file(input_path: Path, output_dir: Path, batch_size: int = 25) -> list[dict[str, Any]]:
    """Review candidates in checkpointed batches and produce final exports."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    rows = _read_input(input_path)
    fingerprint_source = json.dumps(rows, ensure_ascii=False, sort_keys=True)
    fingerprint = hashlib.sha256((fingerprint_source + "|" + MODEL).encode("utf-8")).hexdigest()
    checkpoint = output_dir / "review_checkpoint.json"
    state: dict[str, Any] = {"fingerprint": fingerprint, "completed_batches": {}}
    if checkpoint.exists():
        old = json.loads(checkpoint.read_text(encoding="utf-8"))
        if old.get("fingerprint") == fingerprint:
            state = old
            print("Resuming: previously completed batches will be reused.")
        else:
            print("Input changed: starting a new review checkpoint; old checkpoint is preserved as review_checkpoint.previous.json.")
            previous = checkpoint.with_name("review_checkpoint.previous.json")
            previous.write_text(checkpoint.read_text(encoding="utf-8"), encoding="utf-8")
    reviewer = ApiReviewer()
    batches = [rows[i:i + batch_size] for i in range(0, len(rows), batch_size)]
    for index, batch in enumerate(batches):
        key = str(index)
        if key not in state["completed_batches"]:
            print(f"Reviewing batch {index + 1}/{len(batches)} ({len(batch)} rows)...")
            reviewed = reviewer.review_batch(batch)
            state["completed_batches"][key] = reviewed
            _atomic_json(checkpoint, state)
            # Incremental outputs survive interruption too.
            partial = []
            for b in range(len(batches)):
                partial.extend(state["completed_batches"].get(str(b), []))
            _write_outputs(output_dir, partial)
        else:
            print(f"Skipping completed batch {index + 1}/{len(batches)}")
    final_rows = []
    for index in range(len(batches)):
        final_rows.extend(state["completed_batches"][str(index)])
    _write_outputs(output_dir, final_rows)
    print(f"Completed {len(final_rows)} rows. Output: {output_dir}")
    return final_rows


def main() -> None:
    """Parse review command-line arguments and run the reviewer."""
    parser = argparse.ArgumentParser(description="Review glossary candidates with GapGPT and export Excel/CSV.")
    parser.add_argument("input", type=Path, help="Candidates or glossary file (.xlsx, .xlsm, .csv, .json)")
    parser.add_argument("--output-dir", type=Path, default=Path("data/glossary-review"))
    parser.add_argument("--batch-size", type=int, default=25)
    args = parser.parse_args()
    review_file(args.input, args.output_dir, args.batch_size)


if __name__ == "__main__":
    main()
