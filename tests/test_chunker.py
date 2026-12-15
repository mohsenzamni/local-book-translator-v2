from book_translator.chunker import split_into_chunks


def test_chunking_creates_chunks():
    text = "A" * 20 + "\n\n" + "B" * 20 + "\n\n" + "C" * 20
    chunks = split_into_chunks(text, max_chars=45)
    assert len(chunks) >= 2


def test_context_is_provided():
    text = "A" * 20 + "\n\n" + "B" * 20
    chunks = split_into_chunks(text, max_chars=25, context_chars=10)
    assert chunks[1].context
