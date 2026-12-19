"""Classify extracted glossary candidates with deterministic guardrails."""

from __future__ import annotations

import json
import re
import time
from typing import Any

import requests

from book_translator.config import (
    API_KEY,
    BASE_URL,
    MODEL,
    MAX_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
)

_SYSTEM_PROMPT = """
You are a terminology analyst for an English-to-Persian technical translation
of the book AI Engineering.

The glossary is ONLY for stable technical terminology. It is NOT a general
English-Persian dictionary.

Classify each candidate as exactly one of:
- specialized: a meaningful technical concept, method, architecture, metric,
  model family, dataset concept, or domain-specific phrase;
- general: ordinary English, broad generic nouns, verbs, or adjectives that
  the translator can translate naturally from context;
- proper_name: a named product, organization, person, model, or technology.

Important rules:
1. Frequency is NOT evidence that a word is specialized.
2. Standalone words such as "model", "data", "method", "system", "approach",
   "task", "result", "process", and "problem" are normally general.
3. A meaningful phrase such as "foundation model", "training data",
   "prompt engineering", or "retrieval-augmented generation" can be specialized.
4. Preserve established acronyms (AI, ML, RAG, API, GPU, PEFT, LoRA, GPT).
5. Do not translate proper names unless there is a widely established Persian
   form. For acronyms, keep the acronym in the suggested translation.
6. Use all supplied contexts. If the candidate is ambiguous, explain the
   ambiguity briefly in Persian.
7. If a candidate is a symbol or a one-letter label whose meaning depends on
   adjacent numbers or notation, classify it as general; do not create a
   context-free translation.
8. Merge variants only conceptually: use the supplied canonical candidate
   spelling and mention meaningful variants in the definition only if useful.
9. Do not invent definitions unsupported by the contexts.

Return ONLY valid JSON:
{
  "terms": [
    {
      "term": "exact candidate spelling",
      "classification": "specialized|general|proper_name",
      "category": "short Persian category",
      "definition": "concise Persian definition",
      "ambiguity": "Persian explanation or empty string",
      "suggested_translation": "recommended Persian equivalent",
      "confidence": 0.0
    }
  ]
}

For general candidates, category may be "عمومی"; definition and suggested_translation
must be empty strings. For proper names that should remain unchanged, suggested_translation
should be the original name.
""".strip()

_ALWAYS_GENERAL = {
    "model", "data", "method", "approach", "system", "task", "work",
    "result", "way", "time", "part", "process", "problem", "example",
    "case", "paper", "study",
}
AUTO_APPROVE_CONFIDENCE = 0.75


def _extract_json(content: str) -> dict[str, Any]:
    """Parse the JSON object returned by the terminology-analysis model."""
    content = content.strip()
    content = re.sub(r"^```(?:json)?\s*", "", content, flags=re.IGNORECASE)
    content = re.sub(r"\s*```$", "", content)
    start = content.find("{")
    end = content.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Model response did not contain a JSON object.")
    result = json.loads(content[start:end + 1])
    if not isinstance(result, dict) or not isinstance(result.get("terms"), list):
        raise ValueError("Model response JSON has no 'terms' array.")
    return result


def _normalize_result(candidate: dict, result: dict) -> dict:
    """Combine candidate evidence with validated model classification fields."""
    term = str(candidate["term"])
    classification = str(result.get("classification", "general")).strip().lower()
    if classification not in {"specialized", "general", "proper_name"}:
        classification = "general"

    # Deterministic guardrail for obvious generic standalone nouns.
    if len(term.split()) == 1 and term.casefold() in _ALWAYS_GENERAL:
        classification = "general"

    translation = str(result.get("suggested_translation", "") or "").strip()
    definition = str(result.get("definition", "") or "").strip()
    ambiguity = str(result.get("ambiguity", "") or "").strip()
    try:
        confidence = float(result.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    if classification == "general":
        translation = ""
        definition = ""
    elif classification == "proper_name" and not translation:
        translation = term

    auto_approved = (
        classification in {"specialized", "proper_name"}
        and confidence >= AUTO_APPROVE_CONFIDENCE
        and not ambiguity
        and bool(translation)
    )

    return {
        **candidate,
        "classification": classification,
        "category": str(result.get("category", "عمومی" if classification == "general" else "نامشخص")),
        "definition": definition,
        "ambiguity": ambiguity,
        "suggested_translation": translation,
        "confidence": confidence,
        "status": (
            "approved" if auto_approved
            else "pending" if classification in {"specialized", "proper_name"}
            else "excluded"
        ),
        "approved_translation": translation if auto_approved else "",
    }


class GlossaryAnalyzer:
    """Call the configured language model to analyze glossary candidates."""

    def __init__(self, *, article: bool = False) -> None:
        """Validate API credentials and prepare a reusable HTTP session."""
        if not API_KEY:
            raise RuntimeError("GAPGPT_API_KEY is missing from .env")
        self.endpoint = f"{BASE_URL}/chat/completions"
        self.session = requests.Session()
        self.system_prompt = (
            _SYSTEM_PROMPT.replace("the book AI Engineering", "a technical article")
            if article else _SYSTEM_PROMPT
        )

    def analyze_batch(self, candidates: list[dict]) -> list[dict]:
        """Analyze a single batch and return the model's term records."""
        payload = {
            "model": MODEL,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {
                    "role": "user",
                    "content": (
                        "Analyze these candidate terms. Treat 'variants' as "
                        "surface forms of the same candidate, not separate terms:\n"
                        + json.dumps(candidates, ensure_ascii=False, indent=2)
                    ),
                },
            ],
        }
        headers = {
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        }

        last_error: Exception | None = None
        for attempt in range(MAX_RETRIES):
            try:
                response = self.session.post(
                    self.endpoint,
                    headers=headers,
                    json=payload,
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
                response.raise_for_status()
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                return _extract_json(content)["terms"]
            except (
                requests.RequestException, KeyError, IndexError, TypeError, ValueError
            ) as exc:
                last_error = exc
                if attempt + 1 < MAX_RETRIES:
                    time.sleep(2 ** attempt)

        raise RuntimeError(
            f"Glossary analysis failed after retries: {last_error}"
        ) from last_error

    def analyze(
        self,
        candidates: list[dict],
        *,
        batch_size: int = 35,
    ) -> list[dict]:
        """Analyze candidates in batches and retain input order in the result."""
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1.")

        analyzed: dict[str, dict] = {}
        batches = [
            candidates[i:i + batch_size]
            for i in range(0, len(candidates), batch_size)
        ]

        for batch_index, batch in enumerate(batches, start=1):
            print(f"Analyzing terminology batch {batch_index}/{len(batches)}...")
            results = self.analyze_batch(batch)
            for item in results:
                if isinstance(item, dict) and item.get("term"):
                    analyzed[str(item["term"]).casefold()] = item

        return [
            _normalize_result(
                candidate,
                analyzed.get(candidate["term"].casefold(), {}),
            )
            for candidate in candidates
        ]
