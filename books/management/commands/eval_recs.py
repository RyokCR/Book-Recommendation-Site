import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from books import recommend


class Command(BaseCommand):
    help = "Run the recommendation test set against the current catalog (AI-1, docs/recommendation-ranking.md §13)."

    def add_arguments(self, parser):
        parser.add_argument("--cases", type=Path, default=Path(settings.BASE_DIR) / "eval" / "rec_cases.json")
        parser.add_argument("--w", type=float, default=recommend.W)
        parser.add_argument("--beta", type=float, default=recommend.BETA)
        parser.add_argument("--quiet", action="store_true", help="only print PASS/FAIL lines")

    def handle(self, cases, w, beta, quiet, **options):
        all_cases = json.loads(cases.read_text(encoding="utf-8"))["cases"]
        failed = 0
        self.stdout.write(
            f"K={recommend.K} w={w} beta={beta} top_n={recommend.TOP_N} "
            f"max_per_author={recommend.MAX_PER_AUTHOR} attribution_min_sim={recommend.ATTRIBUTION_MIN_SIM}"
        )
        for case in all_cases:
            result = recommend.recommend(case["seeds"], w=w, beta=beta)
            ids = [r.book["id"] for r in result.items]
            problems = []
            if len(result.seeds) != len(case["seeds"]):
                problems.append("seed missing from catalog")
            if case.get("expect_any") and not set(case["expect_any"]) & set(ids):
                problems.append("none of expect_any in top 5")
            if set(case.get("expect_none", [])) & set(ids):
                problems.append("an expect_none book is in top 5")
            if case.get("cover_all_seeds") and {r.best_seed for r in result.items} != set(result.seeds):
                problems.append("not every seed has a result")
            failed += bool(problems)

            self.stdout.write(f"\n{'FAIL' if problems else 'PASS'}  {case['name']}" + (f"  ({'; '.join(problems)})" if problems else ""))
            for r in [] if quiet else result.items:
                attr = f"  <- {result.seeds[r.best_seed]} ({r.best_sim:.2f})" if r.attributed else ""
                self.stdout.write(f"      {r.score:.3f}  {r.book['title'][:48]} | {r.book['author_names'][0]}{attr}")

        self.stdout.write(f"\n{len(all_cases) - failed}/{len(all_cases)} passed")
        if failed:
            raise CommandError(f"{failed} recommendation case(s) failed")
