
"""Send context-aware English-to-Persian translation requests to the API."""

import time

import requests

from book_translator.config import (
    API_KEY,
    BASE_URL,
    MODEL,
    MAX_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
)
from book_translator.glossary import relevant_terms


SYSTEM_PROMPT = """
You are a professional English-to-Persian translator specializing
in artificial intelligence, machine learning, and software engineering.

Your task is to produce a complete, accurate, natural, publication-quality
Persian translation of the supplied English text.

STRICT REQUIREMENTS:

1. Translate the entire source. Never summarize, shorten, omit, or
   invent information.

2. Preserve the original structure and order:
   - headings and subheadings
   - paragraphs and paragraph boundaries
   - numbered and bulleted lists
   - quotations and attributions
   - tables and their rows
   - notes and captions
   - Markdown formatting and code fences
   - Image anchor tokens such as [[[IMAGE_000001]]]. Preserve every image token exactly; never translate, remove, renumber, or duplicate it.

3. Preserve all technical meaning, reasoning, examples, qualifications,
   and relationships between sentences.

4. Use fluent, natural, formal Persian. Avoid literal translations
   that sound unnatural in Persian.

5. Use the supplied glossary consistently. Do not randomly replace
   an approved technical term with synonyms.

6. Keep names, product names, URLs, code, commands, identifiers,
   mathematical expressions, and acronyms accurate.

7. Keep technical acronyms such as RAG, LLM, API, GPU, and SQL
   in their original Latin form when appropriate.

8. Do not translate the previous context. It is provided only
   to help maintain terminology and continuity.

9. Do not add introductions, conclusions, translator notes,
   explanations, or comments.

10. Return only the translated text. Do not surround it with
    explanations or Markdown code fences unless the source itself
    contains code fences.
""".strip()


class Translator:
    """Translate source segments using the configured chat-completions service."""

    def __init__(self, glossary: dict[str, str]) -> None:
        """Validate API configuration and prepare a reusable HTTP session."""
        if not API_KEY:
            raise RuntimeError(
                "GAPGPT_API_KEY is missing from .env"
            )

        self.glossary = glossary
        self.session = requests.Session()
        self.endpoint = f"{BASE_URL}/chat/completions"

    def translate(
        self,
        text: str,
        context: str = "",
    ) -> str:
        """Translate one chunk, retrying transient failures with backoff."""
        terms = relevant_terms(text, self.glossary)

        glossary_text = "\n".join(
            f"- {source}: {target}"
            for source, target in terms.items()
        )

        if not glossary_text:
            glossary_text = "(No matching glossary terms)"

        user_prompt = f"""
Translate the following source segment into Persian.

PREVIOUS CONTEXT:
This is only for understanding continuity and terminology.
Do not translate or repeat it.

{context or "(No previous context)"}

APPROVED GLOSSARY:
{glossary_text}

SOURCE TEXT:
{text}
""".strip()

        payload = {
            "model": MODEL,
            "temperature": 0.2,
            "messages": [
                {
                    "role": "system",
                    "content": SYSTEM_PROMPT,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        headers = {
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        }

        last_error = None

        for attempt in range(MAX_RETRIES):
            try:
                response = self.session.post(
                    self.endpoint,
                    headers=headers,
                    json=payload,
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )

                response.raise_for_status()

                data = response.json()
                result = (
                    data["choices"][0]["message"]["content"]
                    .strip()
                )

                if not result:
                    raise ValueError(
                        "API returned an empty translation."
                    )

                return result

            except requests.HTTPError as exc:
                last_error = exc

                status = (
                    exc.response.status_code
                    if exc.response is not None
                    else None
                )

                # Do not retry authentication or invalid-request errors.
                retryable = (
                    status == 429
                    or (status is not None and status >= 500)
                )

                if not retryable or attempt + 1 >= MAX_RETRIES:
                    break

            except (
                requests.Timeout,
                requests.ConnectionError,
                requests.RequestException,
                KeyError,
                IndexError,
                ValueError,
            ) as exc:
                last_error = exc

                if attempt + 1 >= MAX_RETRIES:
                    break

            time.sleep(2 ** attempt)

        raise RuntimeError(
            f"Translation failed after {MAX_RETRIES} attempts: "
            f"{last_error}"
        )
