
"""SQLite translation-cache implementation retained for compatibility."""

import sqlite3
from pathlib import Path

from book_translator.models import TextChunk


class TranslationStorage:
    """Manage cached translations and invalidate entries when source changes."""

    def __init__(self, db_path: Path) -> None:
        """Create the database parent directory and initialize its schema."""
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        """Open a row-addressable SQLite connection."""
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        """Create the chunk cache table if this is a fresh database."""
        with self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS chunks ("
                "document_id TEXT NOT NULL, "
                "chunk_index INTEGER NOT NULL, "
                "source_text TEXT NOT NULL, "
                "translated_text TEXT, "
                "status TEXT NOT NULL DEFAULT 'pending', "
                "PRIMARY KEY (document_id, chunk_index))"
            )

    def prepare_chunks(
        self,
        document_id: str,
        chunks: list[TextChunk],
    ) -> None:
        """Upsert current chunks, invalidating changed or removed source rows."""
        with self._connect() as connection:
            for chunk in chunks:
                connection.execute(
                    "INSERT INTO chunks "
                    "(document_id, chunk_index, source_text, translated_text, status) "
                    "VALUES (?, ?, ?, NULL, 'pending') "
                    "ON CONFLICT(document_id, chunk_index) DO UPDATE SET "
                    "translated_text = CASE "
                    "WHEN chunks.source_text != excluded.source_text THEN NULL "
                    "ELSE chunks.translated_text END, "
                    "status = CASE "
                    "WHEN chunks.source_text != excluded.source_text THEN 'pending' "
                    "ELSE chunks.status END, "
                    "source_text = excluded.source_text",
                    (document_id, chunk.index, chunk.text),
                )

            connection.execute(
                "DELETE FROM chunks "
                "WHERE document_id = ? AND chunk_index >= ?",
                (document_id, len(chunks)),
            )

    def clear_translations(self, document_id: str) -> None:
        """Clear translated values for one document/range without deleting text."""
        with self._connect() as connection:
            connection.execute(
                "UPDATE chunks "
                "SET translated_text = NULL, status = 'pending' "
                "WHERE document_id = ?",
                (document_id,),
            )

    def get_translation(
        self,
        document_id: str,
        index: int,
    ) -> str | None:
        """Return a cached translation, or None when the chunk is untranslated."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT translated_text FROM chunks "
                "WHERE document_id = ? AND chunk_index = ?",
                (document_id, index),
            ).fetchone()

        return row["translated_text"] if row else None

    def save_translation(
        self,
        document_id: str,
        index: int,
        text: str,
    ) -> None:
        """Save a translated chunk and mark it complete."""
        with self._connect() as connection:
            connection.execute(
                "UPDATE chunks "
                "SET translated_text = ?, status = 'translated' "
                "WHERE document_id = ? AND chunk_index = ?",
                (text, document_id, index),
            )

    def get_all_translations(self, document_id: str) -> list[str]:
        """Return a document's translations ordered by their chunk indices."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT translated_text FROM chunks "
                "WHERE document_id = ? ORDER BY chunk_index",
                (document_id,),
            ).fetchall()

        return [row["translated_text"] or "" for row in rows]
