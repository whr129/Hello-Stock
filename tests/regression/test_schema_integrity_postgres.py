"""Exercise the real 0010 → 0011 boundary on the disposable PostgreSQL database."""

import os
import subprocess
import sys
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from test_alert_storage_postgres import URL, safe_url

from news_agent.storage.models import Article, Source

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


def _run(*args: str, success: bool = True) -> str:
    result = subprocess.run(
        [sys.executable, *args],
        env={**os.environ, "DATABASE_URL": safe_url(), "PYTHONPATH": "src"},
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) == success, result.stderr
    return result.stdout + result.stderr


def test_schema_upgrade_refuses_missing_history_and_keeps_both_sources():
    db = create_engine(make_url(safe_url()).set(drivername="postgresql+psycopg"))
    url = f"https://example.invalid/{uuid4().hex}"
    published = datetime(2001, 2, 3, tzinfo=UTC)
    source_ids, article_ids = [], []
    embedding_id = None
    try:
        _run("-m", "alembic", "downgrade", "0010_source_articles")
        with db.begin() as conn:
            for i in range(2):
                source_id = conn.scalar(
                    Source.__table__.insert()
                    .values(url=f"{url}/{i}", name="Synthetic", external_account="")
                    .returning(Source.id)
                )
                source_ids.append(source_id)
                article_ids.append(
                    conn.scalar(
                        Article.__table__.insert()
                        .values(
                            source_id=source_id,
                            url=url,
                            title="Synthetic",
                            content_hash="copy",
                            published_at=None,
                            created_at=published if i else None,
                            source_verified=bool(i),
                        )
                        .returning(Article.id)
                    )
                )
            embedding_id = conn.scalar(
                text("""
                INSERT INTO article_embeddings
                    (article_id, embedding, embedding_model, chunk_metadata)
                VALUES (NULL, array_fill(0.0, ARRAY[1536])::vector, 'synthetic', '{}')
                RETURNING id
            """)
            )
        for args in [
            ("migrations/versions/0011_schema_integrity.py",),
            ("-m", "alembic", "upgrade", "head"),
        ]:
            diagnostic = _run(*args, success=False)
            assert "article_embeddings.article_id=1" in diagnostic
            assert "articles.created_at=1" in diagnostic
            assert url not in diagnostic
        with db.begin() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == (
                "0010_source_articles"
            )
            assert (
                conn.scalar(
                    text("SELECT count(*) FROM articles WHERE url=:url AND created_at IS NULL"),
                    {"url": url},
                )
                == 1
            )
            # Restore only the known fixture facts, never infer either value in the migration.
            conn.execute(
                text("UPDATE articles SET created_at=:stamp WHERE id=:id"),
                {"stamp": published, "id": article_ids[0]},
            )
            conn.execute(
                text("UPDATE article_embeddings SET article_id=:article WHERE id=:id"),
                {"article": article_ids[0], "id": embedding_id},
            )
        _run("migrations/versions/0011_schema_integrity.py")
        _run("-m", "alembic", "upgrade", "head")
        _run("-m", "alembic", "check")
        with db.connect() as conn:
            result = conn.execute(
                text("""
                SELECT id, source_id, source_verified, created_at, published_at
                FROM articles WHERE url=:url ORDER BY id
            """),
                {"url": url},
            ).all()
            assert result == [
                (article_ids[i], source_ids[i], bool(i), published, None) for i in range(2)
            ]
            inspector = inspect(conn)
            assert any(
                c["column_names"] == ["public_id"]
                for c in inspector.get_unique_constraints("long_term_memories")
            )
            assert not any(
                i["name"] == "ix_long_term_memories_public_id"
                for i in inspector.get_indexes("long_term_memories")
            )
            for table in ("article_embeddings", "summary_embeddings", "memory_embeddings"):
                assert inspector.get_foreign_keys(table)[0]["options"]["ondelete"] == "CASCADE"
                assert all(not c["nullable"] for c in inspector.get_columns(table))
    finally:
        with db.begin() as conn:
            if embedding_id is not None:
                conn.execute(
                    text("DELETE FROM article_embeddings WHERE id=:id"), {"id": embedding_id}
                )
            conn.execute(Article.__table__.delete().where(Article.id.in_(article_ids)))
            conn.execute(Source.__table__.delete().where(Source.id.in_(source_ids)))
        db.dispose()
        _run("-m", "alembic", "upgrade", "head")


def test_upgrade_cannot_remove_the_only_remaining_unique_index():
    db = create_engine(make_url(safe_url()).set(drivername="postgresql+psycopg"))
    try:
        _run("-m", "alembic", "downgrade", "0010_source_articles")
        with db.begin() as conn:
            conn.exec_driver_sql(
                "ALTER TABLE long_term_memories DROP CONSTRAINT long_term_memories_public_id_key"
            )
        try:
            result = _run("-m", "alembic", "upgrade", "head", success=False)
            assert "Unexpected memory public ID uniqueness objects" in result
            with db.connect() as conn:
                assert any(
                    i["unique"] and i["column_names"] == ["public_id"]
                    for i in inspect(conn).get_indexes("long_term_memories")
                )
        finally:
            with db.begin() as conn:
                conn.exec_driver_sql("ALTER TABLE long_term_memories ADD UNIQUE (public_id)")
    finally:
        db.dispose()
        _run("-m", "alembic", "upgrade", "head")
