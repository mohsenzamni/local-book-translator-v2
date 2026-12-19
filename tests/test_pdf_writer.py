from pathlib import Path
from types import SimpleNamespace

from book_translator import article_parser, pdf_writer
from book_translator.pdf_writer import markdown_to_html


def test_markdown_to_html_renders_article_image_and_clickable_link(tmp_path):
    image_paths = {}
    for index in range(1, 5):
        image_path = tmp_path / f"article-image-{index}.png"
        image_path.write_bytes(b"image data")
        image_paths[f"IMAGE_{index:06d}"] = image_path

    rendered = markdown_to_html(
        "Read [the documentation](https://example.com/docs).\n\n"
        "[[[IMAGE_000001]]](https://example.com/photo)\n\n"
        "- [[[IMAGE_000002]]]\n\n"
        "> Quoted [[[IMAGE_000003]]]\n\n"
        "| Image |\n| --- |\n| [[[IMAGE_000004]]] |",
        images=image_paths,
    )

    assert (
        '<a href="https://example.com/docs">the documentation</a>' in rendered
    )
    assert (
        '<a href="https://example.com/photo"><figure class="document-image">'
        in rendered
    )
    assert rendered.count("<img src=") == 4
    for image_path in image_paths.values():
        assert f'<img src="{image_path.resolve().as_uri()}"' in rendered


def test_article_images_render_in_lists_quotes_tables_and_image_links(tmp_path):
    parser = article_parser._DocumentParser()
    parser.feed(
        "<article>"
        "<ul><li><img src='/list.png'></li></ul>"
        "<blockquote><p><img src='/quote.png'></p></blockquote>"
        "<table><tr><td><img src='/table.png'></td></tr></table>"
        "<p><a href='/photo'><img src='/linked.png'></a></p>"
        "</article>"
    )
    sources = []
    markdown = article_parser._render(
        article_parser._article_node(parser.root),
        "https://example.com/article",
        sources,
    )
    image_paths = {}
    for index in range(1, 5):
        image_path = tmp_path / f"article-image-{index}.png"
        image_path.write_bytes(b"image data")
        image_paths[f"IMAGE_{index:06d}"] = image_path

    rendered = markdown_to_html(markdown, images=image_paths)

    assert len(sources) == 4
    assert rendered.count("<img src=") == 4
    assert (
        '<a href="https://example.com/photo"><figure class="document-image">'
        in rendered
    )


def test_create_pdf_keeps_article_image_and_link_in_printed_html(
    monkeypatch, tmp_path
):
    image_path = tmp_path / "linked-image.png"
    image_path.write_bytes(b"image data")
    output_path = tmp_path / "article.pdf"
    monkeypatch.setattr(
        pdf_writer,
        "_find_browser",
        lambda: Path("/fake/chromium"),
    )

    def fake_run(_command, **_kwargs):
        output_path.write_bytes(b"pdf")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(pdf_writer.subprocess, "run", fake_run)

    pdf_writer.create_pdf(
        ["[[[IMAGE_000001]]](https://example.com/photo)"],
        output_path,
        images=[
            article_parser.ArticleImage(
                image_id="IMAGE_000001",
                path=image_path,
            )
        ],
    )

    html_output = output_path.with_suffix(".html").read_text(encoding="utf-8")
    assert (
        '<a href="https://example.com/photo"><figure class="document-image">'
        in html_output
    )
    assert f'<img src="{image_path.resolve().as_uri()}"' in html_output
    assert output_path.read_bytes() == b"pdf"
