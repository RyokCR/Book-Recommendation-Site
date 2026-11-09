import json

from django.test import SimpleTestCase, TestCase
from pgvector.django import MaxInnerProduct

from books import catalog
from books.genres import genres_for
from books.models import Book

ENGLISH = (
    "A young wizard discovers that he has magical powers and is sent to a school where he learns "
    "about his past, makes friends, and faces the dark lord who killed his parents."
)
FRENCH = (
    "Un jeune sorcier découvre ses pouvoirs magiques et part dans une école où il apprend la vérité "
    "sur son passé, se fait des amis et affronte le seigneur des ténèbres qui a tué ses parents."
)


def work(n, description=ENGLISH, **extra):
    data = {
        "key": f"/works/OL{n}W",
        "title": f"Book {n}",
        "authors": [{"author": {"key": f"/authors/OL{n}A"}, "type": {"key": "/type/author_role"}}],
        "subjects": ["Fantasy", "Magic", "fantasy"],
        "description": {"type": "/type/text", "value": description},
        **extra,
    }
    return data


def dump_line(data, kind="work"):
    return f"/type/{kind}\t{data['key']}\t1\t2026-01-01T00:00:00\t{json.dumps(data)}\n"


class ParsingTests(SimpleTestCase):
    def test_count_reading_log(self):
        lines = ["/works/OL1W\t\\N\tAlready Read\t2026-08-28\n"] * 3 + ["/works/OL2W\t/books/OL9M\tWant to Read\t2026-08-28\n"]
        self.assertEqual(catalog.count_reading_log(lines), {"OL1W": 3, "OL2W": 1})

    def test_parse_work(self):
        book = catalog.parse_work(work(7, first_publish_date="March 1997", covers=[-1, 42]))
        self.assertEqual(book["id"], "OL7W")
        self.assertEqual(book["author_keys"], ["OL7A"])
        self.assertEqual(book["subjects"], ["fantasy", "magic"])  # lowercased, deduplicated
        self.assertEqual(book["first_publish_year"], 1997)
        self.assertEqual(book["cover_id"], 42)
        self.assertEqual(book["genres"], ["fantasy"])

    def test_parse_work_drops_future_years(self):
        self.assertIsNone(catalog.parse_work(work(1, first_publish_date="9999"))["first_publish_year"])

    def test_parse_work_accepts_plain_string_description(self):
        self.assertIsNotNone(catalog.parse_work(work(1, description=None) | {"description": ENGLISH}))

    def test_parse_work_strips_edition_notes(self):
        book = catalog.parse_work(work(1, description=ENGLISH + "\n----------\nAlso contained in: [x](y)"))
        self.assertEqual(book["description"], ENGLISH)

    def test_parse_work_rejects_dr3_failures(self):
        self.assertIsNone(catalog.parse_work(work(1, description=FRENCH)))
        self.assertIsNone(catalog.parse_work(work(1, description="Too short.")))
        self.assertIsNone(catalog.parse_work(work(1, subjects=[])))
        self.assertIsNone(catalog.parse_work(work(1, authors=[])))
        data = work(1)
        del data["description"]
        self.assertIsNone(catalog.parse_work(data))

    def test_select_works_ranks_by_count_then_work_number(self):
        lines = [dump_line(work(n)) for n in (5, 3, 9, 4, 8)] + [dump_line(work(6, description=FRENCH))]
        counts = {"OL5W": 2, "OL3W": 2, "OL9W": 7, "OL4W": 1, "OL6W": 50}  # OL8W has no entries
        books = catalog.select_works(lines, counts, size=3)
        self.assertEqual([b["id"] for b in books], ["OL9W", "OL3W", "OL5W"])
        self.assertEqual(books[0]["popularity"], 7)

    def test_attach_authors_drops_unresolved(self):
        books = [catalog.parse_work(work(1)), catalog.parse_work(work(2))]
        names = catalog.author_names([dump_line({"key": "/authors/OL1A", "name": "Ann Author"}, "author")], {"OL1A", "OL2A"})
        kept = catalog.attach_authors(books, names)
        self.assertEqual([(b["id"], b["author_names"]) for b in kept], [("OL1W", ["Ann Author"])])


class GenreTests(SimpleTestCase):
    def test_whole_word_matching(self):
        self.assertEqual(genres_for(["fiction, fantasy, general"]), ["fantasy"])
        self.assertEqual(genres_for(["smart cities", "partying"]), [])  # no "art" inside other words
        self.assertEqual(genres_for(["art, modern"]), ["arts-hobbies"])

    def test_excludes_apply_per_subject(self):
        self.assertEqual(genres_for(["science fiction"]), ["science-fiction"])  # not "science"
        self.assertEqual(genres_for(["history, fiction"]), [])  # not "history"
        self.assertEqual(genres_for(["history, fiction", "world history"]), ["history"])
        self.assertEqual(genres_for(["young adult fiction", "juvenile fiction"]), ["children", "young-adult"])

    def test_false_matches_found_in_the_catalog(self):
        # From the 2026-11-08 genre report on the 50k catalog.
        self.assertEqual(genres_for(["english literature, history and criticism"]), ["classics"])
        self.assertEqual(genres_for(["political science", "social science", "military art and science"]), [])
        self.assertEqual(genres_for(["loss (psychology)"]), [])
        self.assertEqual(genres_for(["psychology"]), ["self-help"])
        self.assertEqual(genres_for(["natural history"]), ["science"])


class DedupeTests(SimpleTestCase):
    def test_keeps_most_popular_per_title_and_author(self):
        books = [
            {"id": "OL1W", "title": "Pride and Prejudice", "author_names": ["Jane Austen"]},
            {"id": "OL2W", "title": "The 100 (The 100 Series, Book 1)", "author_names": ["Kass Morgan"]},
            {"id": "OL3W", "title": "pride and prejudice", "author_names": ["Jane  Austen"]},
            {"id": "OL4W", "title": "The 100", "author_names": ["Kass Morgan"]},
            {"id": "OL5W", "title": "Dog Man: Fetch-22", "author_names": ["Dav Pilkey"]},
            {"id": "OL6W", "title": "Dog Man: Lord of the Fleas", "author_names": ["Dav Pilkey"]},
            {"id": "OL7W", "title": "Pride and Prejudice", "author_names": ["Someone Else"]},
        ]
        self.assertEqual([b["id"] for b in catalog.dedupe(books)], ["OL1W", "OL2W", "OL5W", "OL6W", "OL7W"])


class LoadTests(TestCase):
    def test_load_books_replaces_catalog(self):
        books = catalog.attach_authors(
            [catalog.parse_work(work(1)), catalog.parse_work(work(2))], {"OL1A": "Ann Author", "OL2A": "Bo Writer"}
        )
        for book in books:
            book["popularity"] = 1
        vectors = [[1.0] + [0.0] * 383, [0.0, 1.0] + [0.0] * 382]
        catalog.load_books(books, vectors)
        catalog.load_books(books, vectors)  # a re-run replaces, not appends

        self.assertEqual(Book.objects.count(), 2)
        nearest = Book.objects.order_by(MaxInnerProduct("embedding", [0.0, 1.0] + [0.0] * 382)).first()
        self.assertEqual(nearest.id, "OL2W")
        self.assertEqual(Book.objects.filter(search="author").count(), 1)  # author names are searchable
        self.assertEqual(Book.objects.get(id="OL1W").genres, ["fantasy"])
        self.assertEqual(catalog.catalog_stats()[0], 2)


class SmokeTests(TestCase):
    def test_healthz(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")

    def test_index(self):
        self.assertEqual(self.client.get("/").status_code, 200)


class SearchColumnTests(TestCase):
    """The search columns built by load_books (docs/search-design.md §3)."""

    def setUp(self):
        books = catalog.attach_authors([catalog.parse_work(work(1))], {"OL1A": "Gabriel García Márquez"})
        books[0].update(title="Cien años de soledad", popularity=1)
        catalog.load_books(books, [[1.0] + [0.0] * 383])

    def search(self, text):
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM book WHERE search @@ websearch_to_tsquery('english', unaccent(%s))", [text])
            return cursor.fetchone()[0]

    def test_accents_are_folded_in_title_and_author(self):
        self.assertEqual(self.search("garcia marquez"), 1)
        self.assertEqual(self.search("Márquez"), 1)
        self.assertEqual(self.search("anos soledad"), 1)

    def test_search_text_for_typo_fallback(self):
        self.assertEqual(Book.objects.get(id="OL1W").search_text, "cien anos de soledad gabriel garcia marquez")


def load_catalog(*specs):
    """Load test books: (number, title, author, popularity, year, subjects)."""
    books = []
    for n, title, author, popularity, year, subjects in specs:
        book = catalog.parse_work(work(n, subjects=subjects, first_publish_date=str(year or "")))
        book.update(title=title, author_names=[author], popularity=popularity)
        books.append(book)
    catalog.load_books(books, [[1.0] + [0.0] * 383 for _ in books])


class SearchTests(TestCase):
    """docs/search-design.md §4–§7."""

    def setUp(self):
        load_catalog(
            (1, "The Hobbit", "J.R.R. Tolkien", 5302, 1937, ["fantasy"]),
            (2, "The Silmarillion", "J.R.R. Tolkien", 1214, None, ["fantasy", "mythology"]),
            (3, "Tolkien and the Great War", "John Garth", 19, 2003, ["biography"]),
            (4, "Dune", "Frank Herbert", 4506, 1965, ["science fiction"]),
            (5, "Dune, Dune Messiah, Children of Dune", "Frank Herbert", 70, None, ["science fiction"]),
            (6, "Relato de un náufrago", "Gabriel García Márquez", 138, 1970, ["shipwrecks"]),
        )

    def ids(self, **kwargs):
        from books import search

        result = search.search(**kwargs)
        return [b.id for b in result.books], result

    def test_popularity_outweighs_small_relevance_gaps(self):
        self.assertEqual(self.ids(q="dune")[0][:2], ["OL4W", "OL5W"])  # Dune before the box set
        self.assertEqual(self.ids(q="tolkien")[0][0], "OL1W")  # his most popular book, not a book about him

    def test_accents_are_ignored(self):
        self.assertEqual(self.ids(q="garcia marquez")[0], ["OL6W"])

    def test_typo_fallback(self):
        ids, result = self.ids(q="hobit")
        self.assertEqual(ids[0], "OL1W")
        self.assertTrue(result.fuzzy)
        self.assertTrue(self.ids(q="the")[1].fuzzy)  # stopword-only query goes to the fallback
        self.assertEqual(self.ids(q="zzqqxx")[0], [])

    def test_filters_and_browse_mode(self):
        self.assertEqual(self.ids(q="dune", genre="fantasy")[0], [])
        self.assertEqual(self.ids(genre="fantasy")[0], ["OL1W", "OL2W"])  # browse: most popular first
        self.assertEqual(self.ids(q="tolkien", year_from=1900, year_to=1950)[0], ["OL1W"])  # no-year books hidden
        self.assertEqual(self.ids()[1].books, [])  # no query, no filters: nothing

    def test_search_page(self):
        response = self.client.get("/search", {"q": "hobit"})
        self.assertContains(response, "Showing close matches for")
        self.assertContains(response, 'href="/books/OL1W"')
        response = self.client.get("/search", {"q": "zzqqxx", "genre": "fantasy"})
        self.assertContains(response, "No books found")
        self.assertContains(response, "remove some filters")

    def test_search_page_validates_input(self):
        response = self.client.get("/search", {"q": "dune", "year_from": 2000, "year_to": 1900})
        self.assertContains(response, "Must be the same as or later than the start year.")
        self.assertNotContains(response, "About ")
        self.assertEqual(self.client.get("/search", {"q": "dune", "page": 999}).status_code, 200)  # clamped
        self.assertEqual(self.client.get("/search", {"genre": "not-a-genre"}).status_code, 200)

    def test_book_detail(self):
        response = self.client.get("/books/OL1W")
        self.assertContains(response, "The Hobbit")
        self.assertContains(response, "https://openlibrary.org/works/OL1W")
        self.assertContains(response, "Fantasy")
        self.assertEqual(self.client.get("/books/OL999W").status_code, 404)
        self.assertEqual(self.client.get("/books/not-an-id").status_code, 404)
