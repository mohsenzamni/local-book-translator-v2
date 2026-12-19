"""Small typed data models shared by the translation pipeline."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TextChunk:
    """One indexed source segment and optional preceding context for translation."""

    index: int
    text: str
    context: str = ""
