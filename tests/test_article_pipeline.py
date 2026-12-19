from book_translator import article_parser, pipeline


def test_translate_article_uses_shared_translation_pipeline(monkeypatch, tmp_path):
    article = article_parser.HtmlArticle(
        title="Effective Agents",
        markdown="# Effective Agents\n\nArticle text.\n\n[[[IMAGE_000001]]]",
        url="https://example.com/article",
        images=[
            article_parser.ArticleImage(
                image_id="IMAGE_000001",
                path=tmp_path / "article-image.png",
            )
        ],
    )
    captured = {}

    monkeypatch.setattr(pipeline, "fetch_article", lambda _url: article)
    monkeypatch.setattr(pipeline, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(
        pipeline,
        "_translate_source",
        lambda doc_id, source, output, force, images=None: captured.update(
            doc_id=doc_id,
            source=source,
            output=output,
            force=force,
            images=images,
        ),
    )

    pipeline.translate_article_url(article.url, force=True)

    assert captured["doc_id"]
    assert captured["source"] == article.markdown
    assert captured["output"] == tmp_path / "Effective-Agents-fa.pdf"
    assert captured["force"] is True
    assert captured["images"] == article.images
