import json

from book_translator.glossary_analyzer import _normalize_result
from book_translator.glossary_builder import import_approved_terms


def test_analyzer_auto_approves_confident_unambiguous_terminology():
    result = _normalize_result(
        {"term": "prompt engineering"},
        {
            "classification": "specialized",
            "suggested_translation": "مهندسی پرامپت",
            "confidence": 0.9,
            "ambiguity": "",
        },
    )

    assert result["status"] == "approved"
    assert result["approved_translation"] == "مهندسی پرامپت"


def test_analyzer_keeps_ambiguous_or_low_confidence_terms_pending():
    ambiguous = _normalize_result(
        {"term": "application"},
        {
            "classification": "specialized",
            "suggested_translation": "کاربرد",
            "confidence": 0.95,
            "ambiguity": "ممکن است به اپلیکیشن نیز اشاره کند.",
        },
    )
    uncertain = _normalize_result(
        {"term": "retrieval model"},
        {
            "classification": "specialized",
            "suggested_translation": "مدل بازیابی",
            "confidence": 0.7,
            "ambiguity": "",
        },
    )

    assert ambiguous["status"] == "pending"
    assert uncertain["status"] == "pending"


def test_import_accepts_only_safe_ai_recommendations_and_adds_variants(tmp_path):
    review_path = tmp_path / "review.json"
    output_path = tmp_path / "glossary.json"
    review_path.write_text(
        json.dumps(
            [
                {
                    "term": "prompt engineering",
                    "variants": ["prompt engineerings"],
                    "classification": "specialized",
                    "recommended_status": "approved",
                    "confidence": 0.9,
                    "suggested_translation": "مهندسی پرامپت",
                },
                {
                    "term": "application",
                    "classification": "specialized",
                    "recommended_status": "approved",
                    "confidence": 0.95,
                    "ambiguity": "مبهم",
                    "suggested_translation": "کاربرد",
                },
            ]
        ),
        encoding="utf-8",
    )

    import_approved_terms(review_path, output_path)

    assert json.loads(output_path.read_text(encoding="utf-8")) == {
        "prompt engineering": "مهندسی پرامپت",
        "prompt engineerings": "مهندسی پرامپت",
    }
