import json
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from books import recommend
from books.explain import explain as explain_recs
from books.management.commands.import_catalog import EMBED_MODEL


class Command(BaseCommand):
    help = "Run the recommendation test set against the current catalog (AI-1, AI-2, docs/recommendation-ranking.md §13)."

    def add_arguments(self, parser):
        parser.add_argument("--cases", type=Path, default=Path(settings.BASE_DIR) / "eval" / "rec_cases.json")
        parser.add_argument("--w", type=float, default=recommend.W)
        parser.add_argument("--beta", type=float, default=recommend.BETA)
        parser.add_argument("--quiet", action="store_true", help="only print PASS/FAIL lines")
        parser.add_argument(
            "--explain", action="store_true",
            help="also generate the LLM explanations (real calls, ~100 neurons per case) and write --report (AI-2)",
        )
        parser.add_argument("--report", type=Path, default=Path(settings.BASE_DIR) / "docs" / "eval-results.md")

    def handle(self, cases, w, beta, quiet, explain, report, **options):
        all_cases = json.loads(cases.read_text(encoding="utf-8"))["cases"]
        failed = 0
        params = (
            f"K={recommend.K} w={w} beta={beta} top_n={recommend.TOP_N} "
            f"max_per_author={recommend.MAX_PER_AUTHOR} attribution_min_sim={recommend.ATTRIBUTION_MIN_SIM}"
        )
        self.stdout.write(params)
        lines = [
            f"# Recommendation eval results ({date.today()})",
            "",
            "Written by `manage.py eval_recs --explain` (AI-1, AI-2, AI-4). Review every explanation against the",
            "book data for invented plot details, characters, settings, awards or authors.",
            "",
            f"- Embeddings: `{EMBED_MODEL}`",
            f"- LLM: `{settings.LLM_MODEL}`, prompt `{settings.PROMPT_VERSION}`",
            f"- Ranking: `{params}`",
        ]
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
            texts = explain_recs(list(result.seeds), ids) if explain and ids else {}

            verdict = f"{'FAIL' if problems else 'PASS'}  {case['name']}" + (f"  ({'; '.join(problems)})" if problems else "")
            self.stdout.write(f"\n{verdict}")
            lines += ["", f"## {verdict}", "", "Selected: " + "; ".join(f"*{t}*" for t in result.seeds.values()), ""]
            for n, r in enumerate(result.items, 1):  # --quiet only shortens the console; the report stays complete
                attr = f"  <- {result.seeds[r.best_seed]} ({r.best_sim:.2f})" if r.attributed else ""
                if not quiet:
                    self.stdout.write(f"      {r.score:.3f}  {r.book['title'][:48]} | {r.book['author_names'][0]}{attr}")
                if explain:
                    text = texts.get(r.book["id"]) or "(unavailable)"
                    if not quiet:
                        self.stdout.write(f"             {text}")
                    similar = f" Most similar to *{result.seeds[r.best_seed]}*." if r.attributed else ""
                    lines += [f"{n}. **{r.book['title']}** ({r.book['id']}), {r.book['author_names'][0]}.{similar}",
                              f"   {text}"]

        self.stdout.write(f"\n{len(all_cases) - failed}/{len(all_cases)} passed")
        if explain:
            report.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.stdout.write(f"Explanations written to {report}")
        if failed:
            raise CommandError(f"{failed} recommendation case(s) failed")
