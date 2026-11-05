import time
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from books import catalog

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"  # 384 dimensions; recorded for AI-4


class Command(BaseCommand):
    help = "Rebuild the catalog from Open Library dumps (docs/system-design.md §6)."

    def add_arguments(self, parser):
        parser.add_argument("--dump-dir", type=Path, required=True)
        parser.add_argument("--dump-date", required=True, help="e.g. 2026-10-31")
        parser.add_argument("--size", type=int, required=True, help="number of books (CATALOG_SIZE)")

    def handle(self, dump_dir, dump_date, size, **options):
        paths = {name: dump_dir / f"ol_dump_{name}_{dump_date}.txt.gz" for name in ("works", "authors", "reading-log")}
        missing = [str(p) for p in paths.values() if not p.exists()]
        if missing:
            raise CommandError(f"Missing dump files: {', '.join(missing)}")
        started = time.monotonic()

        def step(message):
            self.stdout.write(f"[{time.monotonic() - started:6.0f}s] {message}", ending="\n")
            self.stdout.flush()

        with catalog.open_dump(paths["reading-log"]) as lines:
            counts = catalog.count_reading_log(lines)
        step(f"reading log: {len(counts):,} works with entries")

        with catalog.open_dump(paths["works"]) as lines:
            # 10% extra covers duplicates and unresolved authors (~1% each in the 10k run).
            books = catalog.select_works(lines, counts, size + size // 10)
        step(f"works: {len(books):,} selected (DR-3 filter, ranked by reading-log count)")

        wanted = {key for book in books for key in book["author_keys"]}
        with catalog.open_dump(paths["authors"]) as lines:
            names = catalog.author_names(lines, wanted)
        books = catalog.attach_authors(books, names)
        step(f"authors: {len(names):,} resolved, {len(books):,} books with at least one author")
        books = catalog.dedupe(books)[:size]
        step(f"dedupe: {len(books):,} books after removing duplicate title + author")
        if not books:
            raise CommandError("No books selected; nothing loaded.")

        from sentence_transformers import SentenceTransformer  # import-only dependency

        model = SentenceTransformer(EMBED_MODEL, device="cpu")
        embeddings = model.encode(
            [catalog.embedding_text(b) for b in books], batch_size=64, normalize_embeddings=True, show_progress_bar=False
        )
        step(f"embeddings: {len(embeddings):,} x {embeddings.shape[1]} ({EMBED_MODEL})")

        catalog.load_books(books, embeddings)
        count, table_bytes, db_bytes = catalog.catalog_stats()
        step("loaded")
        self.stdout.write(
            f"SUMMARY books={count} book_table_bytes={table_bytes} database_bytes={db_bytes} "
            f"bytes_per_book={table_bytes // max(count, 1)} dump={dump_date} model={EMBED_MODEL}"
        )
