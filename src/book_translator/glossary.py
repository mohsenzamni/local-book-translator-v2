"""Load approved terminology and find the longest relevant source terms."""

import json
import re
from pathlib import Path


def load_glossary(path: Path) -> dict[str, str]:
    """Read an optional JSON object mapping English terms to Persian terms."""
    if not path.exists():
        return {}

    with path.open(
        "r",
        encoding="utf-8-sig",
    ) as file:
        data = json.load(file)

    if not isinstance(data, dict):
        raise ValueError(
            "Glossary must be a JSON object."
        )

    return {
        str(source): str(target)
        for source, target in data.items()
    }


def relevant_terms(
    text: str,
    glossary: dict[str, str],
) -> dict[str, str]:
    """Return matching terms, preferring longer matches over overlapping ones."""
    matches: dict[str, str] = {}
    occupied: list[tuple[int, int]] = []

    lowered = text.casefold()

    terms = sorted(
        glossary.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    )

    for source, target in terms:
        pattern = (
            r"(?<!\w)"
            + re.escape(source.casefold())
            + r"(?!\w)"
        )

        for match in re.finditer(pattern, lowered):
            start, end = match.span()

            overlaps = any(
                start < existing_end
                and end > existing_start
                for existing_start, existing_end in occupied
            )

            if not overlaps:
                matches[source] = target
                occupied.append((start, end))
                break

    return matches
