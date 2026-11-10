from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.contrib.postgres.search import SearchVectorField
from django.db import models
from django.db.models.functions import Cast
from pgvector.django import HalfVectorField, HnswIndex, VectorField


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
            # Half precision halves the index (98 -> ~49 MB), so less of it is paged out on the small free-tier
            # server; cold lookups were the slow part of recommendations (system-design §10). Similarities
            # are still computed from the full-precision column.
            HnswIndex(OpClass(Cast("embedding", HalfVectorField(dimensions=384)), name="halfvec_ip_ops"),
                      name="book_embedding_half_hnsw"),
        ]


class UsageCounter(models.Model):
    """Rate-limit and LLM-quota counters (NFR-4); see docs/system-design.md §2.2."""

    pk = models.CompositePrimaryKey("key", "window_start")
    key = models.TextField()  # ip:<sha256> or llm:global
    window_start = models.DateTimeField()
    count = models.IntegerField()

    class Meta:
        db_table = "usage_counter"
