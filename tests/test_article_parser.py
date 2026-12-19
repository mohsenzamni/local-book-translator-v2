from io import BytesIO

import pytest
import requests

from book_translator import article_parser


class _FakeResponse:
    is_redirect = False
    is_permanent_redirect = False
    headers = {"Content-Type": "text/html; charset=utf-8"}
    apparent_encoding = "utf-8"
    encoding = "utf-8"

    def __init__(self, content):
        self.content = content

    def iter_content(self, chunk_size):
        yield self.content

    def raise_for_status(self):
        pass

    def close(self):
        pass


class _FakeSession:
    def __init__(self, response):
        self.response = response

    def get(self, *args, **kwargs):
        return self.response


def test_fetch_article_extracts_article_and_omits_page_navigation(monkeypatch):
    source = b"""
    <html><head><title>Article</title></head>
      <body><nav>Navigation text</nav>
        <main><article>
          <h1>Building Effective Agents</h1>
          <p>Agents use tools to complete tasks.</p>
          <p>Read the <a href="https://example.com/docs">documentation</a>.</p>
          <script>tracking code</script>
        </article></main>
        <footer>Footer text</footer>
      </body>
    </html>
    """
    monkeypatch.setattr(
        article_parser.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("8.8.8.8", 443))],
    )
    monkeypatch.setattr(
        article_parser.requests,
        "Session",
        lambda: _FakeSession(_FakeResponse(source)),
    )

    result = article_parser.fetch_article("https://example.com/article")

    assert result.title == "Building Effective Agents"
    assert "# Building Effective Agents" in result.markdown
    assert "Agents use tools to complete tasks." in result.markdown
    assert "\n\nAgents use tools" in result.markdown
    assert "[documentation](https://example.com/docs)" in result.markdown
    assert "Navigation text" not in result.markdown
    assert "Footer text" not in result.markdown
    assert "tracking code" not in result.markdown


def test_fetch_article_rejects_non_public_hosts(monkeypatch):
    monkeypatch.setattr(
        article_parser.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("127.0.0.1", 80))],
    )

    with pytest.raises(ValueError, match="public IP"):
        article_parser.fetch_article("http://localhost/article")


@pytest.mark.parametrize(
    ("body_encoding", "detected_encoding", "header_encoding"),
    [
        ("utf-8", "utf-8", "iso-8859-1"),
        ("windows-1252", None, "windows-1252"),
        ("utf-8", None, None),
    ],
)
def test_fetch_article_decodes_streamed_response(
    monkeypatch, body_encoding, detected_encoding, header_encoding
):
    source = "<article><h1>Caf\u00e9</h1><p>Readable text.</p></article>"
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = "text/html"
    response.encoding = header_encoding
    response.raw = BytesIO(source.encode(body_encoding))
    monkeypatch.setattr(
        article_parser.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("8.8.8.8", 443))],
    )
    monkeypatch.setattr(
        article_parser.requests, "Session", lambda: _FakeSession(response)
    )

    class Detector:
        @staticmethod
        def detect(content):
            assert content == source.encode(body_encoding)
            return {"encoding": detected_encoding}

    monkeypatch.setattr(article_parser.requests.compat, "chardet", Detector)

    result = article_parser.fetch_article("https://example.com/article")

    assert result.title == "Caf\u00e9"
    assert "Readable text." in result.markdown


def test_fetch_article_rejects_oversized_stream(monkeypatch):
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = "text/html"
    response.raw = BytesIO(b"<article>Too large</article>")
    monkeypatch.setattr(article_parser, "_MAX_PAGE_BYTES", 10)
    monkeypatch.setattr(
        article_parser.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("8.8.8.8", 443))],
    )
    monkeypatch.setattr(
        article_parser.requests, "Session", lambda: _FakeSession(response)
    )

    with pytest.raises(ValueError, match="5 MB size limit"):
        article_parser.fetch_article("https://example.com/article")
