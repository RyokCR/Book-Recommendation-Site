from collections import Counter

from django.core.management.base import BaseCommand

from books.genres import GENRES, _COMPILED
from books.models import Book


class Command(BaseCommand):
    help = "Show how books/genres.py classifies the current catalog (docs/search-design.md §6.1)."

    def add_arguments(self, parser):
        parser.add_argument("--subjects", type=int, default=8, help="matched subjects to show per genre")

    def handle(self, subjects, **options):
        books = Book.objects.values_list("subjects", flat=True).iterator(chunk_size=5000)
        per_genre = Counter()
        matched = {key: Counter() for key in GENRES}
        none = total = 0
        for book_subjects in books:
            total += 1
            hit = False
            for key, (include, exclude) in _COMPILED.items():
                hits = [s for s in book_subjects if include.search(s) and not (exclude and exclude.search(s))]
                if hits:
                    hit = True
                    per_genre[key] += 1
                    matched[key].update(hits)
            none += not hit

        self.stdout.write(f"{total:,} books, {none:,} ({none / max(total, 1):.0%}) with no genre\n")
        for key, (label, _, _) in GENRES.items():
            top = ", ".join(f"{s} ({n})" for s, n in matched[key].most_common(subjects))
            self.stdout.write(f"{label:<26} {per_genre[key]:>6,}  {top}")
