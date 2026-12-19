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


def test_fetch_article_extracts_article_and_preserves_images_and_links(
    monkeypatch, tmp_path
):
    source = b"""
    <html><head><title>Article</title></head>
      <body><nav>Navigation text</nav>
        <main><article>
          <h1>Building Effective Agents</h1>
          <p>Agents use tools to complete tasks.</p>
          <p>Read the <a href="https://example.com/docs">documentation</a>.</p>
          <p>Article text <img src="diagram.png" alt="Diagram description"> continues.</p>
          <p><img srcset="/small.png 1x, /large.png 2x" alt="Responsive diagram"></p>
          <p><a href="/photo"><img src="/linked.png" alt="Linked diagram"></a></p>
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
    image_path = tmp_path / "diagram.png"
    image_path.write_bytes(b"image data")
    downloaded = []
    monkeypatch.setattr(
        article_parser,
        "_download_image",
        lambda image_url, _destination: downloaded.append(image_url) or image_path,
    )

    result = article_parser.fetch_article("https://example.com/article")

    assert result.title == "Building Effective Agents"
    assert "# Building Effective Agents" in result.markdown
    assert "Agents use tools to complete tasks." in result.markdown
    assert "\n\nAgents use tools" in result.markdown
    assert "[documentation](https://example.com/docs)" in result.markdown
    assert "[[[IMAGE_000001]]]" in result.markdown
    assert "[[[IMAGE_000002]]]" in result.markdown
    assert "[[[IMAGE_000003]]](https://example.com/photo)" in result.markdown
    assert downloaded == [
        "https://example.com/diagram.png",
        "https://example.com/small.png",
        "https://example.com/linked.png",
    ]
    assert len(result.images) == 3
    assert result.images[0].image_id == "IMAGE_000001"
    assert result.images[0].path == image_path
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


def test_download_article_image_saves_supported_raster_type(monkeypatch, tmp_path):
    response = _FakeResponse(b"png image")
    response.headers = {"Content-Type": "image/png"}
    monkeypatch.setattr(
        article_parser.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("8.8.8.8", 443))],
    )
    monkeypatch.setattr(
        article_parser.requests,
        "Session",
        lambda: _FakeSession(response),
    )

    image_path = article_parser._download_image(
        "https://example.com/image",
        tmp_path / "image_000001",
    )

    assert image_path.name == "image_000001.png"
    assert image_path.read_bytes() == b"png image"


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
