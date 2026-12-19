"""Extract ranked technical-term candidates and cache full-book PDF text."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path


_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "but",
    "by", "can", "could", "did", "do", "does", "doing", "for", "from",
    "had", "has", "have", "having", "he", "her", "here", "hers", "him",
    "his", "how", "i", "if", "in", "into", "is", "it", "its", "may",
    "might", "more", "most", "must", "no", "not", "of", "on", "one",
    "only", "or", "other", "our", "out", "over", "same", "she", "should",
    "so", "some", "such", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "this", "those", "through", "to", "under",
    "up", "us", "very", "was", "we", "were", "what", "when", "where",
    "which", "while", "who", "will", "with", "would", "you", "your",
    "also", "because", "however", "therefore", "thus", "although",
    "often", "typically", "usually", "many", "much", "each", "every",
    "using", "used", "use", "make", "made", "get", "got", "new", "first",
    "second", "third", "different", "large", "small", "good", "well",
    "example", "figure", "table", "chapter", "section",
}

# Common words that frequently appear capitalized at sentence starts.
# They are not useful as standalone entries in a technical glossary.
_GENERIC_SINGLE_WORDS = {
    "model", "models", "data", "method", "methods", "approach", "approaches",
    "system", "systems", "task", "tasks", "work", "works", "result", "results",
    "way", "ways", "time", "times", "part", "parts", "process", "processes",
    "problem", "problems", "example", "examples", "case", "cases", "paper",
    "papers", "study", "studies", "use", "using", "based", "large", "small",
    "new", "different", "first", "second", "following", "important",
    "common", "available", "many", "several", "one", "two", "three",
}

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-'][A-Za-z0-9]+)*")
_ACRONYM_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,9}\b")


@dataclass
class TermCandidate:
    """A normalized glossary candidate with frequency and source evidence."""

    term: str
    frequency: int
    category: str = "unclassified"
    definition: str = ""
    contexts: list[str] | None = None
    ambiguity: str = ""
    suggested_translation: str = ""
    approved_translation: str = ""
    status: str = "pending"
    score: float = 0.0
    variants: list[str] | None = None

    def to_dict(self) -> dict:
        """Return a JSON-friendly candidate, normalizing optional lists."""
        result = asdict(self)
        result["contexts"] = result["contexts"] or []
        result["variants"] = result["variants"] or []
        return result


def _clean_context(text: str, start: int, end: int, radius: int = 150) -> str:
    """Return a compact, whitespace-normalized excerpt around a term."""
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    return re.sub(r"\s+", " ", text[left:right]).strip()


def _singularize_token(token: str) -> str:
    """Conservative plural normalization for English glossary candidates."""
    lower = token.casefold()
    # Acronym plurals such as APIs and GPUs should map to API and GPU.
    if re.fullmatch(r"[A-Z][A-Z0-9]{1,9}s", token):
        return token[:-1]
    if len(lower) > 3 and lower.endswith("ies"):
        return token[:-3] + "y"
    if len(lower) > 3 and lower.endswith("s") and not lower.endswith(
        ("ss", "us", "is")
    ):
        return token[:-1]
    return token


def _canonicalize(words: list[str]) -> tuple[str, str]:
    """
    Return a case-insensitive canonical key and a readable canonical term.
    Only the final token is singularized; original variants are retained.
    """
    normalized = list(words)
    normalized[-1] = _singularize_token(normalized[-1])
    key = " ".join(word.casefold() for word in normalized)
    display = " ".join(normalized)
    return key, display


def _is_acronym(term: str) -> bool:
    """Check whether a term is an uppercase technical acronym."""
    return bool(_ACRONYM_RE.fullmatch(term))


def _is_technical_single_word(term: str) -> bool:
    """Reject ordinary lowercase words while retaining names and acronyms."""
    if len(term) <= 1:
        return False
    if _is_acronym(term) or re.fullmatch(r"[A-Z][A-Z0-9]{1,9}s", term):
        return True
    # Preserve mixed-case technology names such as LoRA and PyTorch.
    if any(char.isupper() for char in term[1:]) and not term.isupper():
        return True
    return False


def extract_candidates(
    text: str,
    *,
    min_frequency: int = 2,
    max_ngram: int = 4,
    max_contexts: int = 3,
) -> list[TermCandidate]:
    """Extract candidate terminology while filtering obvious generic noise."""
    if min_frequency < 1:
        raise ValueError("min_frequency must be at least 1.")
    if not 1 <= max_ngram <= 6:
        raise ValueError("max_ngram must be between 1 and 6.")

    counts: Counter[str] = Counter()
    display: dict[str, str] = {}
    variants: dict[str, set[str]] = defaultdict(set)
    contexts: dict[str, list[str]] = defaultdict(list)

    tokens = list(_WORD_RE.finditer(text))

    for index, token in enumerate(tokens):
        for size in range(1, max_ngram + 1):
            end_index = index + size
            if end_index > len(tokens):
                break

            selected = tokens[index:end_index]
            between = text[selected[0].start():selected[-1].end()]
            if size > 1 and re.search(r"[\n.!?;:]", between):
                break

            words = [item.group(0) for item in selected]
            lowered = [word.casefold() for word in words]

            if size == 1:
                word = words[0]
                if lowered[0] in _STOPWORDS or len(word) <= 1:
                    continue
                if not _is_technical_single_word(word):
                    continue
                if lowered[0] in _GENERIC_SINGLE_WORDS:
                    continue
            else:
                # Reject broken phrases containing standalone symbols and
                # accidental repetitions such as "AI AI".
                if any(len(word) == 1 for word in words):
                    continue
                if any(lowered[i] == lowered[i + 1] for i in range(len(lowered) - 1)):
                    continue
                if lowered[0] in _STOPWORDS or lowered[-1] in _STOPWORDS:
                    continue
                if all(word in _STOPWORDS for word in lowered):
                    continue
                if sum(word not in _STOPWORDS for word in lowered) < 2:
                    continue

            key, canonical_term = _canonicalize(words)
            original_term = " ".join(words)
            counts[key] += 1
            variants[key].add(original_term)

            # Prefer a singular spelling for the displayed canonical form.
            current = display.get(key)
            if current is None or (
                current.split()[-1].casefold().endswith("s")
                and not canonical_term.split()[-1].casefold().endswith("s")
            ):
                display[key] = canonical_term

            if len(contexts[key]) < max_contexts:
                context = _clean_context(
                    text, selected[0].start(), selected[-1].end()
                )
                if context and context not in contexts[key]:
                    contexts[key].append(context)

    # Acronyms are already captured by the token pass above. A second regex
    # pass would double-count them and inflate their frequency.

    candidates: list[TermCandidate] = []
    for key, frequency in counts.items():
        term = display[key]
        is_acronym = _is_acronym(term)
        if frequency < min_frequency and not is_acronym:
            continue

        words = term.split()
        score = frequency * (1.0 + 0.35 * max(0, len(words) - 1))
        if is_acronym:
            score += 2.0
        if len(words) > 1:
            score += 1.0

        candidates.append(
            TermCandidate(
                term=term,
                frequency=frequency,
                contexts=contexts[key],
                score=round(score, 2),
                variants=sorted(variants[key], key=str.casefold),
            )
        )

    candidates.sort(
        key=lambda item: (item.score, item.frequency, len(item.term)),
        reverse=True,
    )
    return candidates


def save_extraction_cache(path: Path, *, pdf_sha256: str, text: str) -> None:
    """Write extracted text atomically alongside the source PDF fingerprint."""
    import json
    from datetime import datetime, timezone

    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pdf_sha256": pdf_sha256,
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "text": text,
    }
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def load_extraction_cache(path: Path, *, pdf_sha256: str) -> str | None:
    """Load cached text only when it matches the current PDF fingerprint."""
    import json

    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if payload.get("pdf_sha256") != pdf_sha256:
        return None
    text = payload.get("text")
    return text if isinstance(text, str) and text.strip() else None
