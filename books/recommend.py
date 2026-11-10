"""Recommendation ranking v0.2 (FR-10–FR-13, FR-18, FR-19; docs/recommendation-ranking.md)."""

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field

from django.db import connection, transaction

from books.catalog import normalize_title

# docs/recommendation-ranking.md §9
K = 40  # what the AI-1 eval validated; 100 cost +50–100% on cold lookups (§9, system-design §10)
W = 0.5
BETA = 0.02  # smallest value passing eval/rec_cases.json (sweep 2026-11-09, §9)
TOP_N = 5
MAX_PER_AUTHOR = 2
MAX_PAGES = 3
ATTRIBUTION_MIN_SIM = 0.5

# Box sets and omnibuses (§5): they repeat books the visitor knows.
_OMNIBUS = re.compile(r"/|\btrilogy\b|\bbox(?:ed)? set\b|\bomnibus\b|\bcollection\b|\bbooks? \d+ ?(?:-|–|to) ?\d+\b", re.I)

_CANDIDATES_SQL = """
WITH seeds AS (SELECT id, embedding FROM book WHERE id = ANY(%(seed_ids)s)),
probes AS (
  SELECT embedding AS v FROM seeds
  UNION ALL
  SELECT AVG(embedding) FROM seeds HAVING COUNT(*) > 1
),
pool AS (
  SELECT DISTINCT n.id FROM probes p
  CROSS JOIN LATERAL (SELECT id FROM book ORDER BY embedding::halfvec(384) <#> p.v::halfvec(384) LIMIT %(probe_limit)s) n
  WHERE n.id <> ALL(%(seed_ids)s) AND n.id <> ALL(%(exclude_ids)s)
)
SELECT b.id, b.title, b.author_names, b.first_publish_year, b.cover_id, b.popularity,
       s.id AS seed_id, -(b.embedding <#> s.embedding) AS sim
FROM pool JOIN book b USING (id) CROSS JOIN seeds s
"""


@dataclass
class Recommendation:
    book: dict  # id, title, author_names, first_publish_year, cover_id, popularity
    score: float
    best_seed: str  # work ID of the closest seed
    best_sim: float
    attributed: bool  # show "Most similar to" (FR-18)


@dataclass
class RecommendationResult:
    items: list = field(default_factory=list)
    seeds: dict = field(default_factory=dict)  # work ID -> title, for the seeds found in the catalog
    has_more: bool = False  # offer "show more" (FR-19)


def _excluded(title, seed_titles):
    """Other editions/adaptations of a seed, and box sets (§5)."""
    if _OMNIBUS.search(title):
        return True
    lowered = title.lower()
    return normalize_title(title) in seed_titles.values() or any(
        lowered.startswith(seed + ",") for seed in seed_titles.values()
    )


def rank(rows, seed_titles, shown_authors=(), top_n=TOP_N, w=W, beta=BETA):
    """Pure ranking over (candidate, seed) similarity rows (§4–§7).

    rows: dicts with the candidate's book fields plus seed_id and sim.
    seed_titles: seed work ID -> title. shown_authors: first authors of books already
    shown on earlier pages, counted toward the author cap (§8).
    Returns (recommendations, candidates_left).
    """
    normalized = {sid: normalize_title(t) for sid, t in seed_titles.items()}
    books = {}
    for row in rows:
        if row["seed_id"] not in seed_titles:
            continue
        entry = books.setdefault(row["id"], {"book": {k: v for k, v in row.items() if k not in ("seed_id", "sim")}, "sims": {}})
        entry["sims"][row["seed_id"]] = row["sim"]

    groups = defaultdict(list)
    for entry in books.values():
        book, sims = entry["book"], entry["sims"]
        if _excluded(book["title"], normalized):
            continue
        best = max(sorted(sims), key=sims.get)  # sorted: ties go to the lower seed ID
        score = w * (sum(sims.values()) / len(sims)) + (1 - w) * sims[best] + beta * math.log(2 + book["popularity"])
        groups[best].append(
            Recommendation(book, score, best, sims[best], len(seed_titles) > 1 and sims[best] >= ATTRIBUTION_MIN_SIM)
        )
    for group in groups.values():
        group.sort(key=lambda r: (-r.score, r.book["id"]))

    # Seeds take turns, strongest group first, so a mixed selection isn't swallowed by one cluster (§6).
    order = sorted(groups, key=lambda s: (-groups[s][0].score, s))
    authors = defaultdict(int)
    for author in shown_authors:
        authors[author] += 1
    kept = []
    while len(kept) < top_n and any(groups.values()):
        for seed in order:
            while groups[seed]:
                rec = groups[seed].pop(0)
                author = rec.book["author_names"][0]
                if authors[author] < MAX_PER_AUTHOR:
                    authors[author] += 1
                    kept.append(rec)
                    break
            if len(kept) == top_n:
                break
    kept.sort(key=lambda r: (-r.score, r.book["id"]))
    return kept, sum(len(g) for g in groups.values())


def recommend(seed_ids, exclude_ids=(), **params):
    """Top recommendations for the selected books, skipping books already shown (FR-10, FR-19).

    params: optional w / beta overrides for rank(), used by eval_recs to compare settings.
    """
    seed_ids, exclude_ids = list(seed_ids), list(exclude_ids)
    probe_limit = K + len(seed_ids) + len(exclude_ids)
    # SET LOCAL needs a transaction (transaction pooler).
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SELECT id, title FROM book WHERE id = ANY(%s)", [seed_ids])
        seed_titles = dict(cursor.fetchall())
        if not seed_titles:
            return RecommendationResult()
        # An HNSW scan returns at most ef_search rows (default 40), whatever the LIMIT says (§3).
        cursor.execute(f"SET LOCAL hnsw.ef_search = {int(probe_limit)}")
        cursor.execute(_CANDIDATES_SQL, {"seed_ids": seed_ids, "exclude_ids": exclude_ids, "probe_limit": probe_limit})
        columns = [c.name for c in cursor.description]
        rows = [dict(zip(columns, r)) for r in cursor.fetchall()]
        shown_authors = []
        if exclude_ids:
            cursor.execute("SELECT author_names[1] FROM book WHERE id = ANY(%s)", [exclude_ids])
            shown_authors = [r[0] for r in cursor.fetchall()]

    items, left = rank(rows, seed_titles, shown_authors, **params)
    page = len(exclude_ids) // TOP_N + 1
    return RecommendationResult(items, seed_titles, has_more=bool(left) and page < MAX_PAGES)
