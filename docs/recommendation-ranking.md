# Recommendation Ranking — Candidate Selection & Scoring

Status: Draft v0.1 · Last updated: 2026-10-11

Covers FR-10, FR-11, FR-12, FR-18 and FR-19 in [requirements.md](requirements.md). The parameter values below are starting points to tune with the AI-1 test set.

## 1. Idea

The ranking combines two ways of comparing books:

- **Average:** compare a candidate with the average of the selected books' vectors. This finds books that suit the whole selection.
- **Per book:** compare a candidate with each selected book on its own. This finds books that strongly match at least one selected book.

The per-book comparisons gather the candidates. Every candidate is then scored both ways and ranked by a blend of the two scores. The per-book comparison also tells us which selected book a recommendation is closest to (FR-18).

## 2. Inputs

- `S` = the selected ("seed") books, with 1 ≤ |S| ≤ 5 (FR-7).
- Each book has a stored embedding `e(b)`, **L2-normalised at import time** so that dot product = cosine similarity.
- `c` = the average of the seed vectors, used only to gather candidates.

## 3. Step 1: Candidate pool

Run one nearest-neighbour query (pgvector, HNSW index) for each **probe**:

- one probe per seed: `e(s)` for each `s ∈ S`
- one probe for the average vector `c`

Each probe returns the top `K + |S|` nearest books. The extra `|S|` makes up for the seeds themselves, which come back near the top and are removed afterwards. Merge the results and remove duplicates and seeds (FR-11).

Pool size is at most `(|S| + 1) · (K + |S|)`, which is 150 books for 5 seeds with K = 20.

With one seed, the seed and the average vector are the same, so run only one probe.

## 4. Step 2: Scoring

For each candidate `b` and each seed `s`, compute `sim(b, s) = e(b) · e(s)`. Then:

| Signal | Formula | Meaning |
|---|---|---|
| `mean(b)` | average over `s` of `sim(b, s)` | Overall fit to the selection. For normalised vectors, `e(b) · c = mean(b)`, so ranking by `mean` gives the same order as ranking by similarity to the average vector. |
| `max(b)` | maximum over `s` of `sim(b, s)` | Strength of the best single match. |
| `best_seed(b)` | the `s` that gives `max(b)` | The attribution shown to the user (FR-18). |

**Final score:**

```
score(b) = w · mean(b) + (1 − w) · max(b)
```

- `w = 1` gives pure average behaviour, which favours books that blend all seeds.
- `w = 0` gives pure per-book behaviour, where each result is a strong match for at least one seed.
- The default `w = 0.5` rewards books that fit the whole set without hiding strong single matches when the seeds are very different from each other.

With one seed, `mean = max`, so `w` has no effect.

## 5. Step 3: Diversity filter and top N

Go down the pool in descending `score` order and keep each candidate unless:

- it is a near-duplicate of a book already kept (FR-12), for example the same normalised title and author, or `sim > DUP_SIM` to a kept book; or
- `MAX_PER_AUTHOR` books by its author are already kept (FR-12).

Stop at `TOP_N` books. If the filter leaves fewer than `TOP_N`, return what's left. A pool of about 150 books makes that unlikely.

## 6. Step 4: Attribution

- Show "Most similar to: *{best_seed}*" only when |S| ≥ 2 and `max(b) ≥ ATTRIBUTION_MIN_SIM`.
- Pass only `best_seed` and the recommended book's metadata to the LLM prompt. This keeps the explanation focused and grounded (FR-14, FR-15) and cuts prompt tokens.
- The attribution is computed in code, so it still shows when the LLM is unavailable (FR-17).

## 7. "Show more" (FR-19)

The server keeps no state (FR-9). Each "show more" request re-runs the whole ranking with one extra input:

- `exclude` = IDs of the recommendations already shown, sent by the browser. Validated server-side as catalog IDs, with at most `TOP_N · MAX_PAGES` entries (NFR-5).

Changes to the steps above:

- **Step 1:** while `exclude` is not empty, each probe fetches `K + |S| + |exclude|` neighbours so the pool doesn't run dry. `exclude` IDs are removed from the pool along with the seeds.
- **Step 3:** the diversity filter starts with the `exclude` books already counted as kept, so the author cap and near-duplicate check apply across pages (FR-12).
- **End of results:** if fewer than `TOP_N` candidates survive, return what's left and tell the UI there are no more. After `MAX_PAGES` pages, stop offering "show more".
- **Explanations:** each page is a new LLM call, counted toward the rate limit and daily quota (NFR-4).

The ranking is deterministic, so re-running it gives the same order and "next 5" is well-defined. Ties are broken by work ID.

## 8. Parameters

All parameters live in configuration and are recorded with results (AI-4).

| Name | Default | Notes |
|---|---|---|
| `K` | 20 | Neighbours per probe, before the extra `|S|`. |
| `w` | 0.5 | Weight of the mean score versus the max score. |
| `TOP_N` | 5 | FR-10. |
| `MAX_PER_AUTHOR` | 2 | FR-12. |
| `DUP_SIM` | TBD | Near-duplicate similarity cutoff. Set from test data. |
| `MAX_PAGES` | 3 | FR-19. Caps "show more" pages and the size of `exclude`. |
| `ATTRIBUTION_MIN_SIM` | TBD | Below this score the attribution is hidden. Depends on the embedding model (Q3). |

## 9. Query sketch

One round trip. `<#>` is pgvector's negative inner product, which ranks the same as cosine on normalised vectors. The average vector does not need re-normalising because scaling doesn't change the order of nearest-neighbour results.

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
    SELECT id FROM book ORDER BY embedding <#> p.v LIMIT %(probe_limit)s  -- K + |S| + |exclude|
  ) n
  WHERE n.id <> ALL(%(seed_ids)s) AND n.id <> ALL(%(exclude_ids)s)
)
SELECT b.id, s.id AS seed_id, -(b.embedding <#> s.embedding) AS sim
FROM pool JOIN book b USING (id)
CROSS JOIN seeds s;
```

This returns one row per (candidate, seed) pair. Scoring (Step 2), the diversity filter (Step 3) and attribution (Step 4) then run in Python, which is a few dozen lines.

## 10. Evaluation

- Run the AI-1 test set with `w ∈ {0, 0.25, 0.5, 0.75, 1}` and keep the value that produces the most "reasonable" lists.
- Include mixed-genre seed sets, where the two methods differ most.
- If the average-vector probe rarely changes the top `TOP_N`, drop it. Scoring by `mean` still keeps the averaging behaviour.
- Check that "show more" pages contain no repeats and still respect the author cap across pages.
