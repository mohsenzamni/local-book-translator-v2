from book_translator.normalizer import normalize_text


def test_normalize_whitespace():
    result = normalize_text("a\r\n\r\nb\u00a0c")
    assert result == "a\n\nb c"
