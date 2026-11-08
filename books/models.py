from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models
from pgvector.django import HnswIndex, VectorField


class Book(models.Model):
    """One Open Library work. Static between imports (DR-8); see docs/system-design.md §2.1."""

    id = models.TextField(primary_key=True)  # Open Library work key, e.g. OL45883W
    title = models.TextField()
    author_keys = ArrayField(models.TextField())
    author_names = ArrayField(models.TextField())
    description = models.TextField()
    subjects = ArrayField(models.TextField())
    first_publish_year = models.IntegerField(null=True)
    cover_id = models.IntegerField(null=True)
    popularity = models.IntegerField()  # reading-log count (DR-4)
    embedding = VectorField(dimensions=384)  # L2-normalised at import
    search = SearchVectorField()  # built at import
    search_text = models.TextField(default="")  # lower(unaccent(title + authors)), typo fallback; built at import
    genres = ArrayField(models.TextField(), default=list)  # keys from books/genres.py (FR-2); built at import

    class Meta:
        db_table = "book"
        indexes = [
            GinIndex(fields=["search"], name="book_search_gin"),
            GinIndex(fields=["subjects"], name="book_subjects_gin"),
            GinIndex(fields=["genres"], name="book_genres_gin"),
            GinIndex(fields=["search_text"], name="book_search_text_trgm", opclasses=["gin_trgm_ops"]),
            models.Index(fields=["first_publish_year"], name="book_year_idx"),
            HnswIndex(name="book_embedding_hnsw", fields=["embedding"], opclasses=["vector_ip_ops"]),
        ]


class UsageCounter(models.Model):
    """Rate-limit and LLM-quota counters (NFR-4); see docs/system-design.md §2.2."""

    pk = models.CompositePrimaryKey("key", "window_start")
    key = models.TextField()  # ip:<sha256> or llm:global
    window_start = models.DateTimeField()
    count = models.IntegerField()

    class Meta:
        db_table = "usage_counter"
