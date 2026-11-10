# Recommendation Ranking — Candidate Selection & Scoring

Status: Approved v0.2 · Last updated: 2026-11-10

Covers FR-10, FR-11, FR-12, FR-18 and FR-19 in [requirements.md](requirements.md). The parameter values below were checked against the 50k catalog (§11) and get tuned further with the AI-1 test set.

**Changes from v0.1** (decided 2026-11-09 after probing the real catalog, §11):
- bigger candidate pool (`K` = 40; planned as 100, see §3);
- a popularity term in the score;
- editions, adaptations and box sets of the seed books are excluded;
- seeds take turns filling the result slots;
- the `DUP_SIM` cutoff is dropped;
- the attribution cutoff is set to 0.5.

## 1. Idea

The ranking combines two ways of comparing books:

- **Average:** compare a candidate with the average of the selected books' vectors. This finds books that suit the whole selection.
- **Per book:** compare a candidate with each selected book on its own. This finds books that strongly match at least one selected book.

The per-book comparisons gather the candidates. Every candidate is then scored both ways, plus a small popularity term, and ranked. The per-book comparison also tells us which selected book a recommendation is closest to. That's used for the attribution label (FR-18), and so that each selected book gets its share of the results (§6).

## 2. Inputs

- `S` = the selected ("seed") books, with 1 ≤ |S| ≤ 5 (FR-7).
- Each book has a stored embedding `e(b)`, **L2-normalised at import time** so that dot product = cosine similarity.
- `c` = the average of the seed vectors, used only to gather candidates.

## 3. Step 1: Candidate pool

Run one nearest-neighbour query (pgvector, HNSW index) for each **probe**:

- one probe per seed: `e(s)` for each `s ∈ S`
- one probe for the average vector `c` (only when |S| ≥ 2)

Each probe returns the top `K + |S| + |exclude|` nearest books, with `K` = 40. The extras make up for the seeds and already-shown books (§8), which are removed afterwards (FR-11). Results are merged and duplicates removed.

`K` was 20 in v0.1. On the real catalog, the exclusions (§5) and the popularity term (§4) often removed or reordered most of a 20-book pool.

v0.2 planned `K` = 100, but an HNSW scan returns at most `hnsw.ef_search` rows (default 40), whatever the `LIMIT` says. So every probe, the β sweep and the 17/17 eval (§13) actually ran with 40. Found 2026-11-10 while investigating NFR-2. 100 would cost 50–100% more on cold lookups (system-design.md §10), so `K` = 40 was made official, and `recommend()` sets `hnsw.ef_search` to `K + |S| + |exclude|` so the extras for "show more" are real.

The probes use a **half-precision** HNSW index (`embedding::halfvec(384)`, 56 MB instead of 98 MB). Its order can differ slightly from full precision near ties; the similarities used for scoring (§4) still come from the full-precision column. Re-run 2026-11-10: 17/17, with near-identical top 5s.

## 4. Step 2: Scoring

For each candidate `b` and each seed `s`, compute `sim(b, s) = e(b) · e(s)`. Then:

| Signal | Formula | Meaning |
|---|---|---|
| `mean(b)` | average over `s` of `sim(b, s)` | Overall fit to the selection. For normalised vectors, `e(b) · c = mean(b)`, so ranking by `mean` gives the same order as ranking by similarity to the average vector. |
| `max(b)` | maximum over `s` of `sim(b, s)` | Strength of the best single match. |
| `best_seed(b)` | the `s` that gives `max(b)` | The closest seed: used for attribution (FR-18) and for seeds taking turns (§6). |

**Final score:**

```
score(b) = w · mean(b) + (1 − w) · max(b) + β · ln(2 + popularity(b))
```

- `w = 0.5` (unchanged): `w = 1` is pure average behaviour and `w = 0` is pure per-book behaviour. With one seed, `mean = max`, so `w` has no effect.
- **`β = 0.02`, the popularity term (new in v0.2).** Without it, the closest vectors were mostly obscure books with 15–30 readers: fan sequels for *Pride and Prejudice*, little-known habit books for *Atomic Habits*. Well-known matches (*Emma*, *The 7 Habits of Highly Effective People*, *Dune Messiah*) ranked below them. `ln(2 + popularity)` ranges from about 2.8 (15 readers) to 11 (65k readers), so β = 0.02 adds 0.06–0.22. That's enough to lift well-known books, but not enough to beat a clearly better match. It's the same idea as the search ranking (search-design.md §4.1).

  The probe started with 0.03. The sweep in §13 chose 0.02: the smallest value that passes every case the ranking controls. Smaller values let obscure books win again (*Pride and Prejudice*, Dune + P&P). Larger values only add more lift to popular weak matches.

## 5. Exclusions (new in v0.2)

Before scoring, drop a candidate when:

- **Its normalised title equals a seed's normalised title.** These are other editions, adaptations and guides of the same book. Normalisation is the same as the import's duplicate check: lowercase, bracketed suffixes removed, punctuation ignored. Example: for *The Hobbit*, Charles Dixon's graphic novel and Jude Fisher's film guide, both titled "The Hobbit", came first in v0.1.
- **It's an omnibus or box set.** Titles containing `/`, "trilogy", "box set" / "boxed set", "omnibus", "collection" or "books N–M". Also a comma list starting with a seed's title, such as *Dune, Dune Messiah, Children of Dune*. They repeat books the visitor knows and rarely make good recommendations.

## 6. Step 3: Diversity and top N

1. Group the scored candidates by `best_seed`, each group sorted by `score` (ties by work ID).
2. Fill the `TOP_N` slots **round-robin across the groups**, starting with the group whose best candidate scores highest. Within a group, skip a candidate when `MAX_PER_AUTHOR` books by its first author are already kept (FR-12).
3. Show the kept books sorted by `score`.

**Why seeds take turns (new in v0.2):** in v0.1, the seed with the tighter cluster took every slot. *Hobbit + Hunger Games + Harry Potter* returned nothing for Harry Potter, and *Dune + Pride and Prejudice* returned 4 Dune books and 1 for Austen. With turns, every seed gets results: *Mockingjay*, *The Two Towers*, *Chamber of Secrets*, *The Lord of the Rings*, *Catching Fire*.

With one seed there's one group, so step 2 is just the author cap.

If fewer than `TOP_N` candidates survive, return what's left. With `K` = 40 it hasn't happened in the eval cases.

`DUP_SIM` (v0.1) is dropped. The duplicate removal at import (system-design.md §6) plus the exclusions in §5 cover the duplicates it was meant for.

## 7. Step 4: Attribution

- Show "Most similar to: *{best_seed}*" only when |S| ≥ 2 and `max(b) ≥ ATTRIBUTION_MIN_SIM` = **0.5**. In the probe, real links scored 0.55–0.74. The weakest attribution was *Brave New World* ← *Sapiens* at 0.45, which is too loose to claim.
- Pass only `best_seed` and the recommended book's metadata to the LLM prompt (explanations milestone). This keeps the explanation focused and grounded (FR-14, FR-15) and cuts prompt tokens.
- The attribution is computed in code, so it still shows when the LLM is unavailable (FR-17).

## 8. "Show more" (FR-19)

The server keeps no state (FR-9). Each "show more" request re-runs the whole ranking with one extra input:

- `exclude` = IDs of the recommendations already shown, sent by the browser. Validated server-side as work IDs (`OL\d+W`), with at most `TOP_N · MAX_PAGES` entries (NFR-5).

Changes to the steps above:

- **Step 1:** each probe fetches `K + |S| + |exclude|` neighbours, so the pool doesn't run dry. `exclude` IDs are removed from the pool along with the seeds.
- **Step 3:** the author cap counts the `exclude` books as already kept, so it applies across pages (FR-12). Seeds keep taking turns on each page.
- **End of results:** if fewer than `TOP_N` candidates survive, return what's left and tell the UI there are no more. After `MAX_PAGES` pages, stop offering "show more".
- **Explanations:** each page is a new LLM call, counted toward the rate limit and daily quota (NFR-4).

The ranking is deterministic, so re-running it gives the same order and "next 5" is well-defined. Ties are broken by work ID.

## 9. Parameters

All parameters live in configuration and are recorded with results (AI-4).

| Name | Value | Notes |
|---|---|---|
| `K` | 40 | Neighbours per probe, before the extras. Was 20 in v0.1; 100 was planned (§3). Also sets `hnsw.ef_search`. |
| `w` | 0.5 | Weight of the mean score versus the max score. |
| `β` | 0.02 | Popularity weight (§4). Chosen by the sweep in §13. |
| `TOP_N` | 5 | FR-10. |
| `MAX_PER_AUTHOR` | 2 | FR-12. Counts the first author only. |
| `MAX_PAGES` | 3 | FR-19. Caps "show more" pages and the size of `exclude`. |
| `ATTRIBUTION_MIN_SIM` | 0.5 | Below this, the attribution is hidden (§7). |

## 10. Query sketch

One round trip. `<#>` is pgvector's negative inner product, which ranks the same as cosine on normalised vectors. The average vector doesn't need re-normalising, because scaling doesn't change the order of nearest-neighbour results.

```sql
WITH seeds AS (
  SELECT id, embedding FROM book WHERE id = ANY(%(seed_ids)s)
),
probes AS (
  SELECT embedding AS v FROM seeds
  UNION ALL
  SELECT AVG(embedding) FROM seeds HAVING COUNT(*) > 1
),
pool AS (
  SELECT DISTINCT n.id
  FROM probes p
  CROSS JOIN LATERAL (
    SELECT id FROM book ORDER BY embedding::halfvec(384) <#> p.v::halfvec(384)  -- half-precision index
    LIMIT %(probe_limit)s  -- K + |S| + |exclude|, with SET LOCAL hnsw.ef_search to match
  ) n
  WHERE n.id <> ALL(%(seed_ids)s) AND n.id <> ALL(%(exclude_ids)s)
)
SELECT b.id, b.title, b.author_names, b.popularity, s.id AS seed_id, -(b.embedding <#> s.embedding) AS sim
FROM pool JOIN book b USING (id)
CROSS JOIN seeds s;
```

This returns one row per (candidate, seed) pair. The exclusions (§5), scoring (§4), diversity (§6) and attribution (§7) then run in Python as a pure function, which is unit-testable without a database.

## 11. Probe on the 50k catalog (2026-11-09)

Same seed sets, ranked with v0.1 and with v0.2:

| Seeds | v0.1 top 5 | v0.2 top 5 |
|---|---|---|
| *The Hobbit* | Dixon's *Hobbit*, Fisher's *Hobbit* (guide), *The Two Towers*, *The Return of the King*, *City of Dragons* | *The Two Towers*, *The Lord of the Rings*, *City of Dragons*, *The Ruins of Gorlan*, *Rise of the King* |
| *Dune* | Box set, *Paul of Dune*, *Dune Messiah*, *The Winds of Dune*, *Sandworms of Dune* | *Dune Messiah*, *Children of Dune*, *Paul of Dune*, *The Winds of Dune*, *Sandworms of Dune* |
| *Harry Potter 1* | *The Sorcerer's Companion*, *Hogwarts Journal*, *The End of Harry Potter?*, a Harry Potter film book, *Half-Blood Prince* | *Chamber of Secrets*, *Prisoner of Azkaban*, a poster book, *The Cursed Child*, *The Sorcerer's Companion* |
| *Pride and Prejudice* | 5 fan sequels and spin-offs (18–23 readers) | *An Assembly Such as This*, *Emma*, *Darcy & Elizabeth*, *Sense and Sensibility*, *P&P and Zombies* |
| *Atomic Habits* | 5 little-known habit books | Adds *The 7 Habits of Highly Effective People* and *The Power of Habit* |
| *Hobbit + Hunger Games + HP* | 2 Hobbit editions, 3 Hunger Games spin-offs, nothing for HP | *Mockingjay*, *The Two Towers*, *Chamber of Secrets*, *The Lord of the Rings*, *Catching Fire* |
| *Dune + Pride and Prejudice* | 4 Dune, 1 Austen-related | *Dune Messiah*, *Children of Dune*, *Sense and Sensibility*, *Paul of Dune*, *Emma* |
| *It + Sapiens* | 5 Sapiens-like | *Nexus*, *Man after Man*, *Brave New World*, *Skeleton Crew*, *Pet Sematary* |

Server time: 2–10 ms per query once the vector index is in memory. One cold query took 2 s.

## 12. Known limits (accepted 2026-11-09)

- **Series saturation:** *Dune* fills all 5 slots with Dune books, because Brian Herbert and Kevin J. Anderson count as different authors from Frank Herbert. A "same series" cap was considered and rejected. There's no series data in the works dump, and guessing from title words catches Dune but misses most series (*Catching Fire*, *The Two Towers*), while capping unrelated books that share common words. A possible later tweak: count every author on a book toward `MAX_PER_AUTHOR`, not just the first.
- **Companion books** still appear sometimes (*The Sorcerer's Companion*, a Harry Potter poster book). Detecting "books about a book" reliably needs data the catalog doesn't have.

## 13. Evaluation

`eval/rec_cases.json` (AI-1) holds 17 seed sets:
- 10 single seeds;
- 2 review-only cases (*Gone Girl*, and *Nineteen Eighty-Four* for the adaptation limit);
- 5 mixed selections, from two up to five seeds.

A case passes when at least one `expect_any` book is in the top 5, no `expect_none` book is, and, for `cover_all_seeds`, every seed is the closest seed of at least one result.

`python manage.py eval_recs [--w W] [--beta B] [--quiet]` runs the cases against the current catalog. It prints each top 5 with scores and attributions, and exits with an error if any case fails. `--w` and `--beta` override the parameters, for comparing settings.

**β sweep, 2026-11-09, 50k catalog:**

| β | Passed | Failing cases |
|---|---|---|
| 0 | 12/17 | *Harry Potter*, *Pride and Prejudice*, *Atomic Habits*, Dune + P&P: obscure books win |
| 0.01 | 14/17 | *Pride and Prejudice*, Dune + P&P |
| 0.015 | 15/17 | Dune + P&P |
| **0.02** | **17/17** | none |
| 0.025, 0.03 | 17/17 | none, but more lift for popular weak matches |

The Da Vinci Code case originally also expected *Cujo* and *New Moon* to stay out of the top 5. It failed at every β, including 0, because after Dan Brown's books and *Secrets of the Code* nothing else in the catalog scores above 0.5. Slots 4–5 are weak matches whatever the weights are, so that expectation was dropped. It's a gap in the catalog, not in the ranking.

**Result with the v0.2 parameters: 17/17.** Again 17/17 on 2026-11-10 with `K` = 40 made explicit and the half-precision index (§3).

Observations to revisit once the UI is live:
- *Stephen King* results for an *It* seed have similarities of 0.47–0.50, just under `ATTRIBUTION_MIN_SIM`, so they show no "Most similar to" label.
- Companion books still reach the top 5 for *The Hobbit* and *Harry Potter* (§12).

Still to do: check that "show more" pages contain no repeats and respect the author cap across pages. The unit test in `books/tests.py` covers no repeats; the author cap across pages is covered by `RankTests`.
