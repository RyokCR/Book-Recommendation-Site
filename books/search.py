"""Catalog search (FR-1–FR-3, FR-5; docs/search-design.md §4, §6, §7)."""

from dataclasses import dataclass, field
from datetime import date

from django import forms
from django.core.cache import cache
from django.db import connection, transaction

from books.genres import GENRES
from books.models import Book

PAGE_SIZE = 20
MAX_PAGE = 50
FUZZY_THRESHOLD = 0.3  # strict_word_similarity; `tolkein` vs "tolkien" scores 0.33 (§4.2)
_COLUMNS = "b.id, b.title, b.author_names, b.first_publish_year, b.cover_id"


class SearchForm(forms.Form):
    """Validates search input server-side (NFR-5)."""

    q = forms.CharField(required=False, max_length=200, strip=True, label="Title or author")
    genre = forms.ChoiceField(required=False, choices=[("", "Any genre")] + [(k, v[0]) for k, v in GENRES.items()])
    year_from = forms.IntegerField(required=False, min_value=0, max_value=date.today().year, label="From year")
    year_to = forms.IntegerField(required=False, min_value=0, max_value=date.today().year, label="To year")
    page = forms.IntegerField(required=False, min_value=1)

    def clean_page(self):
        return min(self.cleaned_data["page"] or 1, MAX_PAGE)

    def clean(self):
        data = super().clean()
        if data.get("year_from") is not None and data.get("year_to") is not None and data["year_from"] > data["year_to"]:
            self.add_error("year_to", "Must be the same as or later than the start year.")
        return data


@dataclass
class SearchResult:
    books: list = field(default_factory=list)
    total: int = 0
    fuzzy: bool = False  # results came from the typo fallback (§4.2)


def _filters(genre, year_from, year_to):
    sql, params = [], {}
    if genre:
        sql.append("b.genres @> ARRAY[%(genre)s]")
        params["genre"] = genre
    if year_from is not None:
        sql.append("b.first_publish_year >= %(year_from)s")
        params["year_from"] = year_from
    if year_to is not None:
        sql.append("b.first_publish_year <= %(year_to)s")
        params["year_to"] = year_to
    return "".join(f" AND {s}" for s in sql), params


def _run(sql, params):
    books = list(Book.objects.raw(sql, params))
    return books, (books[0].total if books else 0)


def search(q="", genre="", year_from=None, year_to=None, page=1):
    where, params = _filters(genre, year_from, year_to)
    params |= {"q": q, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}

    if not q:  # browse mode (§6.3): filters only, most popular first
        if not where:
            return SearchResult()
        books, total = _run(
            f"SELECT {_COLUMNS}, count(*) OVER () AS total FROM book b WHERE true{where} "
            "ORDER BY b.popularity DESC, b.id LIMIT %(limit)s OFFSET %(offset)s",
            params,
        )
        return SearchResult(books, total)

    # Main path (§4.1). A stopword-only query ("the") becomes an empty tsquery and matches nothing,
    # which sends it to the fallback below.
    books, total = _run(
        "WITH q AS (SELECT websearch_to_tsquery('english', unaccent(%(q)s)) AS ts) "
        f"SELECT {_COLUMNS}, count(*) OVER () AS total FROM book b, q WHERE b.search @@ q.ts{where} "
        "ORDER BY ts_rank(b.search, q.ts) * ln(2 + b.popularity) DESC, b.id LIMIT %(limit)s OFFSET %(offset)s",
        params,
    )
    if books or page > 1:
        return SearchResult(books, total)

    # Typo fallback (§4.2): first page only. SET LOCAL needs a transaction (transaction pooler).
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f"SET LOCAL pg_trgm.strict_word_similarity_threshold = {FUZZY_THRESHOLD}")
        books, _ = _run(
            f"SELECT {_COLUMNS}, 0 AS total FROM book b "
            f"WHERE lower(unaccent(%(q)s)) <<%% b.search_text{where} "
            "ORDER BY strict_word_similarity(lower(unaccent(%(q)s)), b.search_text) * ln(2 + b.popularity) DESC, b.id "
            "LIMIT %(limit)s",
            params,
        )
    return SearchResult(books, len(books), fuzzy=bool(books))


SUGGEST_LIMIT = 8


def suggest(q):
    """Autocomplete matches while typing (FR-6, §5): `harry pot` -> `harry & pot:*`.

    Words are extracted in SQL after unaccent, so no tsquery syntax gets through (NFR-5).
    No words, or stopwords only, gives an empty or NULL query that matches nothing.
    """
    return list(Book.objects.raw(
        "WITH q AS (SELECT to_tsquery('english', NULLIF(array_to_string(ARRAY("
        "  SELECT (regexp_matches(unaccent(%(q)s), '[[:alnum:]]+', 'g'))[1]), ' & '), '') || ':*') AS ts) "
        f"SELECT {_COLUMNS} FROM book b, q WHERE b.search @@ q.ts "
        "ORDER BY ts_rank(b.search, q.ts) * ln(2 + b.popularity) DESC, b.id LIMIT %(limit)s",
        {"q": q, "limit": SUGGEST_LIMIT},
    ))


def genre_counts():
    """Books per genre for the filter list. The catalog only changes on import, so cache for an hour."""

    def count():
        with connection.cursor() as cursor:
            cursor.execute("SELECT g, count(*) FROM book, unnest(genres) g GROUP BY g")
            return dict(cursor.fetchall())

    return cache.get_or_set("genre_counts", count, 3600)
