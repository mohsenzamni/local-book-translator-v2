
"""Split normalized source Markdown into context-aware translation chunks."""

import re

from book_translator.models import TextChunk


def _split_long_block(text: str, max_chars: int) -> list[str]:
    """Split an oversized paragraph at sentence or word boundaries."""
    sentences = re.split(
        r"(?<=[.!?])\s+(?=[A-Z0-9“\"'])",
        text,
    )

    parts: list[str] = []
    current = ""

    for sentence in sentences:
        sentence = sentence.strip()

        if not sentence:
            continue

        if len(sentence) > max_chars:
            if current:
                parts.append(current)
                current = ""

            words = sentence.split()
            word_part = ""

            for word in words:
                candidate = f"{word_part} {word}".strip()

                if len(candidate) > max_chars and word_part:
                    parts.append(word_part)
                    word_part = word
                else:
                    word_part = candidate

            if word_part:
                current = word_part

            continue

        candidate = f"{current} {sentence}".strip()

        if len(candidate) > max_chars and current:
            parts.append(current)
            current = sentence
        else:
            current = candidate

    if current:
        parts.append(current)

    return parts


def split_into_chunks(
    text: str,
    max_chars: int,
    context_chars: int = 500,
) -> list[TextChunk]:
    """Build bounded chunks while keeping headings and prior context useful."""
    if max_chars < 1:
        raise ValueError("max_chars must be greater than zero.")

    if context_chars < 0:
        raise ValueError("context_chars cannot be negative.")

    blocks = [
        block.strip()
        for block in re.split(r"\n\s*\n", text)
        if block.strip()
    ]

    # Keep Markdown headings with the following content block.
    grouped_blocks: list[str] = []
    index = 0

    while index < len(blocks):
        block = blocks[index]

        if re.match(r"^#{1,6}\s+", block) and index + 1 < len(blocks):
            block = block + "\n\n" + blocks[index + 1]
            index += 1

        grouped_blocks.append(block)
        index += 1

    raw_chunks: list[str] = []
    current = ""

    def flush() -> None:
        """Store the pending chunk and reset the accumulator."""
        nonlocal current

        if current.strip():
            raw_chunks.append(current.strip())

        current = ""

    for block in grouped_blocks:
        if len(block) > max_chars:
            flush()

            for part in _split_long_block(block, max_chars):
                if len(part) > max_chars:
                    raise ValueError(
                        "Chunk splitting failed to respect max_chars."
                    )

                raw_chunks.append(part)

            continue

        candidate = (
            f"{current}\n\n{block}"
            if current
            else block
        )

        if len(candidate) > max_chars:
            flush()
            current = block
        else:
            current = candidate

    flush()

    chunks: list[TextChunk] = []
    previous = ""

    for chunk_index, chunk_text in enumerate(raw_chunks):
        chunks.append(
            TextChunk(
                index=chunk_index,
                text=chunk_text,
                context=previous[-context_chars:] if context_chars else "",
            )
        )

        previous = chunk_text

    return chunks
