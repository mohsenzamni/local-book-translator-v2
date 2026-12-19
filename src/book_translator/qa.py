"""Lightweight structural checks that warn about suspicious translations."""

import re


def _count_code_fences(text: str) -> int:
    """Count Markdown code-fence opening/closing markers."""
    return len(re.findall(r"(?m)^```", text))


def _count_table_rows(text: str) -> int:
    """Count lines that appear to belong to a pipe-delimited table."""
    return sum(
        1
        for line in text.splitlines()
        if "|" in line
    )


def _count_list_items(text: str) -> int:
    """Count Markdown ordered and unordered list items."""
    return len(
        re.findall(
            r"(?m)^\s*(?:[-*+]|\d+[.)])\s+",
            text,
        )
    )


def validate_translation(
    source: str,
    translated: str,
) -> list[str]:
    """Return heuristic warnings without rejecting or modifying the translation."""
    issues: list[str] = []

    if not translated.strip():
        return ["Translation is empty."]

    source_length = len(source.strip())
    translated_length = len(translated.strip())

    if (
        source_length > 100
        and translated_length < source_length * 0.15
    ):
        issues.append(
            "Translation is unusually short; possible omissions."
        )

    if (
        source_length > 500
        and translated_length < source_length * 0.3
    ):
        issues.append(
            "Translation is much shorter than the source."
        )

    source_fences = _count_code_fences(source)
    translated_fences = _count_code_fences(translated)

    if source_fences != translated_fences:
        issues.append(
            "Code fence count differs from the source."
        )

    source_lists = _count_list_items(source)
    translated_lists = _count_list_items(translated)

    if source_lists > 0 and translated_lists == 0:
        issues.append(
            "List structure may have been lost."
        )

    source_tables = _count_table_rows(source)
    translated_tables = _count_table_rows(translated)

    if source_tables >= 3 and translated_tables == 0:
        issues.append(
            "Table structure may have been lost."
        )

    if source.count("\n\n") >= 2 and translated.count("\n\n") == 0:
        issues.append(
            "Multiple source paragraphs became one paragraph."
        )

    return issues
