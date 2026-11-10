"""Open Library dump parsing and catalog loading (DR-1–DR-8, docs/system-design.md §6).

Pure functions plus the database load, so they can be tested without the embedding model.
"""

import gzip
import heapq
import json
import re
from collections import Counter
from datetime import date

from django.db import connection, transaction

from books.genres import genres_for

# Common English function words. A description counts as English when enough of its
# words are in this set (DR-3).
# ponytail: stopword heuristic; switch to a language-detection library if spot checks
# find many non-English descriptions (docs/system-design.md §12).
_ENGLISH_WORDS = frozenset(
    "the of and to a in is it that was he she his her with as for on by this from an be "
    "are their they who which at has have but not or its into one when will you after "
    "about more all were been would there what can them him so if out up we".split()
)
_WORD = re.compile(r"[a-z']+")
_YEAR = re.compile(r"\b(\d{4})\b")


def open_dump(path):
    return gzip.open(path, "rt", encoding="utf-8", errors="replace")


def work_number(work_id):
    """OL45883W -> 45883, used as the deterministic tiebreaker (DR-7)."""
    return int(work_id[2:-1])


def count_reading_log(lines):
    """Reading-log lines are `/works/OL..W <tab> edition <tab> shelf <tab> date`."""
    counts = Counter()
    for line in lines:
        key = line.split("\t", 1)[0]
        if key.startswith("/works/"):
            counts[key[7:]] += 1
    return counts


def is_english(text):
    words = _WORD.findall(text.lower())
    if len(words) < 20:  # too short to judge, and too short to embed or explain well
        return False
    return sum(w in _ENGLISH_WORDS for w in words) / len(words) >= 0.2


def clean_description(value):
    if isinstance(value, dict):
        value = value.get("value", "")
    if not isinstance(value, str):
        return ""
    # Open Library appends edition notes after a dashed rule ("----------\nAlso contained in: ...").
    return value.split("----------", 1)[0].strip()


def parse_work(data):
    """Return a book dict for a work that passes DR-3, or None."""
    title = (data.get("title") or "").strip()
    description = clean_description(data.get("description"))
    subjects = list(dict.fromkeys(s.strip().lower() for s in data.get("subjects") or [] if isinstance(s, str) and s.strip()))
    author_keys = [
        a["author"]["key"].rsplit("/", 1)[-1]
        for a in data.get("authors") or []
        if isinstance(a, dict) and isinstance(a.get("author"), dict) and a["author"].get("key")
    ]
    if not (title and subjects and author_keys and is_english(description)):
        return None
    year = _YEAR.search(data.get("first_publish_date") or "")
    year = int(year.group(1)) if year else None
    covers = [c for c in data.get("covers") or [] if isinstance(c, int) and c > 0]
    return {
        "id": data["key"].rsplit("/", 1)[-1],
        "title": title,
        "author_keys": list(dict.fromkeys(author_keys)),
        "description": description,
        "subjects": subjects,
        "genres": genres_for(subjects),
        # Future years (the dump has 9999) are data errors (docs/search-design.md §3).
        "first_publish_year": year if year and year <= date.today().year else None,
        "cover_id": covers[0] if covers else None,
    }


def select_works(lines, counts, size):
    """Top `size` works that pass DR-3, by reading-log count, ties by lower work number (DR-4, DR-7)."""
    heap = []  # min-heap of (count, -number, id, book): the root is the worst kept work
    for line in lines:
        parts = line.split("\t", 4)
        if len(parts) < 5 or parts[0] != "/type/work":
            continue
        work_id = parts[1].rsplit("/", 1)[-1]
        count = counts.get(work_id)
        if not count:
            continue
        rank = (count, -work_number(work_id))
        if len(heap) == size and rank <= heap[0][:2]:
            continue  # can't beat the worst kept work, so skip the JSON parse
        book = parse_work(json.loads(parts[4]))
        if book is None:
            continue
        book["popularity"] = count
        entry = (*rank, work_id, book)
        if len(heap) < size:
            heapq.heappush(heap, entry)
        else:
            heapq.heapreplace(heap, entry)
    return [entry[3] for entry in sorted(heap, reverse=True)]


def author_names(lines, wanted):
    names = {}
    for line in lines:
        parts = line.split("\t", 4)
        if len(parts) < 5 or parts[0] != "/type/author":
            continue
        key = parts[1].rsplit("/", 1)[-1]
        if key in wanted:
            name = (json.loads(parts[4]).get("name") or "").strip()
            if name:
                names[key] = name
    return names


def attach_authors(books, names):
    """Keep only resolved authors; drop books left with none (DR-5)."""
    kept = []
    for book in books:
        pairs = [(k, names[k]) for k in book["author_keys"] if k in names]
        if pairs:
            book["author_keys"], book["author_names"] = map(list, zip(*pairs))
            kept.append(book)
    return kept


def normalize_title(text):
    text = re.split(r"[(\[]", text.lower(), maxsplit=1)[0]  # drop "(Series, Book 1)", "[collection/set]"
    return " ".join(re.findall(r"\w+", text))


def dedupe(books):
    """Keep the first (most popular) book per normalized title + first author (FR-12).

    Open Library often has several works for one book ("Pride and Prejudice" twice), and
    sometimes titles every volume of a series the same ("Amulet" x7). Both would show up
    as identical results, so only the most popular is kept. Subtitles after ":" are kept,
    so "Dog Man: Fetch-22" and "Dog Man: Lord of the Fleas" stay separate.
    """
    seen = set()
    kept = []
    for book in books:
        key = (normalize_title(book["title"]), normalize_title(book["author_names"][0]))
        if key not in seen:
            seen.add(key)
            kept.append(book)
    return kept


def embedding_text(book):
    # Short, high-signal fields first: MiniLM truncates long inputs (DR-6).
    return (
        f"{book['title']}. By {', '.join(book['author_names'])}. "
        f"Subjects: {', '.join(book['subjects'][:10])}. {book['description']}"
    )


_COLUMNS = ["id", "title", "author_keys", "author_names", "description", "subjects", "genres",
            "first_publish_year", "cover_id", "popularity", "embedding"]

# docs/search-design.md §3: one text-search config for title and authors, equal weight, accents
# folded; search_text feeds the pg_trgm typo fallback.
_SEARCH_SQL = (
    "setweight(to_tsvector('english', unaccent(title)), 'A') || "
    "setweight(to_tsvector('english', unaccent(array_to_string(author_names, ' '))), 'A')"
)
_SEARCH_TEXT_SQL = "lower(unaccent(title || ' ' || array_to_string(author_names, ' ')))"


def load_books(books, embeddings):
    """Replace the whole catalog in one transaction (DR-7). On any error the old catalog stays."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL statement_timeout = 0")
        cursor.execute("DROP TABLE IF EXISTS book_load")
        cursor.execute(
            "CREATE TEMP TABLE book_load (id text, title text, author_keys text[], author_names text[], "
            "description text, subjects text[], genres text[], first_publish_year int, cover_id int, "
            "popularity int, embedding text) ON COMMIT DROP"
        )
        with cursor.copy(f"COPY book_load ({', '.join(_COLUMNS)}) FROM STDIN") as copy:
            copy.set_types(["text", "text", "text[]", "text[]", "text", "text[]", "text[]", "int4", "int4", "int4", "text"])
            for book, vector in zip(books, embeddings, strict=True):
                values = [book[c] for c in _COLUMNS[:-1]]
                copy.write_row([*values, "[" + ",".join(f"{x:.6f}" for x in vector) + "]"])
        cursor.execute("TRUNCATE book")
        cursor.execute(
            f"INSERT INTO book ({', '.join(_COLUMNS)}, search, search_text) "
            f"SELECT {', '.join(_COLUMNS[:-1])}, embedding::vector, {_SEARCH_SQL}, {_SEARCH_TEXT_SQL} "
            "FROM book_load"
        )


def catalog_stats():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*), pg_total_relation_size('book'), pg_database_size(current_database()) FROM book"
        )
        return cursor.fetchone()
