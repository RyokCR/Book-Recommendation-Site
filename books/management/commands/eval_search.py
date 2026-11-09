import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from books import search


class Command(BaseCommand):
    help = "Run the search test set against the current catalog (docs/search-design.md §9)."

    def add_arguments(self, parser):
        parser.add_argument("--cases", type=Path, default=Path(settings.BASE_DIR) / "eval" / "search_cases.json")

    def handle(self, cases, **options):
        failed = 0
        all_cases = json.loads(cases.read_text(encoding="utf-8"))["cases"]
        for case in all_cases:
            result = search.search(q=case["q"])
            top = result.books[:3]
            if "expect" in case:
                ok = any(b.id == case["expect"] for b in top)
            elif "author" in case:
                ok = any(case["author"] in name for b in top for name in b.author_names)
            else:
                ok = bool(top)
            if "fuzzy" in case and result.fuzzy != case["fuzzy"]:
                ok = False
            failed += not ok
            path = "fuzzy" if result.fuzzy else "fts"
            line = f"{'PASS' if ok else 'FAIL'}  {case['q']!r:26} [{path}]"
            if not ok:
                line += "  got: " + "; ".join(f"{b.id} {b.title[:30]}" for b in top) or "  got: nothing"
            self.stdout.write(line)
        self.stdout.write(f"\n{len(all_cases) - failed}/{len(all_cases)} passed")
        if failed:
            raise CommandError(f"{failed} search case(s) failed")
