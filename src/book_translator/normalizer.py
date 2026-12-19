
"""Normalize extracted text without removing meaningful paragraph boundaries."""

import re
import unicodedata


def normalize_text(text: str) -> str:
    """Normalize Unicode and whitespace for stable chunking and cache checks."""
    text = unicodedata.normalize("NFC", text)

    text = text.replace("\r\n", "\n")
    text = text.replace("\r", "\n")

    text = text.replace("\u00a0", " ")
    text = text.replace("\u200b", "")
    text = text.replace("\ufeff", "")
    text = text.replace("\u00ad", "")

    # Remove trailing spaces without collapsing meaningful line breaks.
    text = "\n".join(
        line.rstrip()
        for line in text.split("\n")
    )

    # Collapse excessive blank lines.
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()
