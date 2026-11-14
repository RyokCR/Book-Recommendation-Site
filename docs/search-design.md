# Search Design — Catalog Search & Autocomplete

Status: Approved v1.0 · Last updated: 2026-11-08

Covers FR-1 to FR-6 and NFR-1 in [requirements.md](requirements.md). It extends [system-design.md](system-design.md) §2.1, §2.4, §3 and §4.1, and replaces them where they differ.

## 1. Goals

- A visitor finds a known book by typing its title, its author, or both (FR-1).
- Popular books come first when several match.
- Accents, small typos and partial words while typing don't stop a book from being found.
- The genre and year filters narrow the results (FR-2), and work without a text query too, as a browse mode.
- Search responds in under 1 s at p95 (NFR-1).

Not a goal: searching by topic or description ("books about dragons"). That's what recommendations are for.

## 2. Findings from the 50k catalog

Probe run on 2026-11-07 against the 2026-10-31 import, using the current `search` column (title `english` weight A, authors `simple` weight B), `websearch_to_tsquery('english', …)`, ordered by `ts_rank` with popularity as the tiebreaker.

| Query | Top results | Problem |
|---|---|---|
| `harry potter` | Harry Potter books, best first | — |
| `the hobbit`, `hobbit` | Tolkien's *The Hobbit* first | — |
| `sapiens` | *Sapiens* first | — |
| `tolkien` | Books *about* Tolkien first; *The Hobbit* not in the top 3 | Title outranks author, and popularity only breaks exact ties |
| `dune` | *Dune, Dune Messiah, Children of Dune* (70 readers) before *Dune* (4,506) | Same |
| `garcia marquez` | 0 results | The catalog spells it *García Márquez*; no accent folding |
| `hobit` | 0 results | No typo tolerance |
| `the` | 0 results | Stopword-only queries become an empty query |
| `orwell 1984` | Only *SparkNotes for 1984* | The book is titled *Nineteen Eighty-Four*. Not addressed. |

Other findings:
- **Mixed text-search configurations are a bug.** Titles are indexed with `english` (stemmed) and authors with `simple` (not stemmed), but the query is parsed with `english`. Any author name the English stemmer changes fails to match: for example, "Hughes" is stemmed to `hugh`, while the index holds `hughes`.
- **Subjects are noisy:** 92,753 distinct values, a median of 9 per book. Many are not genres (*fiction, general*, *large type books*, *new york times bestseller*).
- **Years:** 29% of books have one. The range includes bad values (max 9999).
- **Extensions:** `unaccent` and `pg_trgm` are both available on Supabase.
- **Speed:** 250–1,900 ms per query measured from the developer's machine. That includes the network delay to Supabase (us-east-1), so it isn't representative of the server.

## 3. Data changes (import + migration)

| Change | Detail |
|---|---|
| `search` (rebuilt) | `setweight(to_tsvector('english', unaccent(title)), 'A') \|\| setweight(to_tsvector('english', unaccent(array_to_string(author_names, ' '))), 'A')`. One configuration for both parts, so query and index always stem the same way. Title and author have equal weight. |
| `search_text` (new, `text`) | `lower(unaccent(title \|\| ' ' \|\| array_to_string(author_names, ' ')))`, for the typo fallback (§5). |
| GIN trigram index on `search_text` | `gin_trgm_ops`. Estimated 10–15 MB; ~230 MB is free. |
| `genres` (new, `text[]`) + GIN index | Genre keys from §6.1, computed at import from `subjects`. |
| `first_publish_year` cleanup | Years after the import year are stored as `NULL`. |
| Migration | Enables `unaccent` and `pg_trgm`, adds the two columns and two indexes. |

`unaccent()` isn't marked immutable in Postgres, so these values can't be generated columns or expression indexes. The import computes them, the same way it already builds `search`. After the migration, one import run fills them.

## 4. Matching and ranking

### 4.1 Full-text match (main path)

```sql
WITH q AS (SELECT websearch_to_tsquery('english', unaccent(%(q)s)) AS ts)
SELECT id, title, author_names, first_publish_year, cover_id, count(*) OVER () AS total
FROM book, q
WHERE search @@ q.ts
  AND (%(genre)s IS NULL OR genres @> ARRAY[%(genre)s])
  AND (%(year_from)s IS NULL OR first_publish_year >= %(year_from)s)
  AND (%(year_to)s IS NULL OR first_publish_year <= %(year_to)s)
ORDER BY ts_rank(search, q.ts) * ln(2 + popularity) DESC, id
LIMIT 20 OFFSET %(offset)s;
```

- `websearch_to_tsquery` supports `"exact phrase"` and `-excluded` words, and never raises a syntax error on user input.
- **Ranking:** text relevance × `ln(2 + popularity)`. The log keeps a 65,000-reader bestseller from burying a much better text match. The `2` keeps books with very few readers above zero. The final constant gets tuned against the test set (§9).
- `id` as the last sort key makes paging stable.

### 4.2 No-match fallback (typos and stopword-only queries)

Used when the query has no searchable words left after stopwords are removed (`numnode(ts) = 0`, e.g. `the`), or when §4.1 returns no rows on page 1.

```sql
-- in one transaction, so SET LOCAL works through the transaction pooler
SET LOCAL pg_trgm.strict_word_similarity_threshold = 0.3;
SELECT id, title, author_names, first_publish_year, cover_id
FROM book
WHERE lower(unaccent(%(q)s)) <<% search_text   -- strict_word_similarity >= threshold, uses the trigram index
  AND <same filters as §4.1>
ORDER BY strict_word_similarity(lower(unaccent(%(q)s)), search_text) * ln(2 + popularity) DESC, id
LIMIT 20;
```

- **`strict_word_similarity`, not `word_similarity`.** The non-strict version matches trigrams across word boundaries. On the real catalog, `hobit` scored 0.67 against "rabbit howls" but only 0.625 against "the hobbit", so the fallback returned rabbit books. The strict version compares whole words only (0.27 vs 0.63).
- **Threshold 0.3**, lower than the 0.5 default, because transposed letters score low: `tolkein` vs "tolkien" is 0.33.
- **Ordered by similarity × popularity**, the same blend as §4.1. Ordering by similarity alone put *Pride/Prejudice* (0.71) above Austen's *Pride and Prejudice* (0.57) for `pride predjudice`.
- Checked on the 50k catalog (2026-11-08): `hobit` → *The Hobbit*, `tolkein` → Tolkien's books, `harry poter` → Harry Potter, `orwel` → *Nineteen Eighty-Four* and *Animal Farm*, `atomic habbits` → *Atomic Habits*, `sapienss` → *Sapiens*, `the` → popular books with "the" in the title.
- The page says **"No exact matches. Showing close matches for '…'"** above these results.
- Only the first page of 20 is shown. A fuzzy result list longer than that isn't useful.

### 4.3 Nothing found (FR-5)

If both paths return nothing: "No books found for '…'". Then a hint: check the spelling, try the author's name, or remove filters (the last only when filters are set).

## 5. Autocomplete (`GET /suggest`, FR-6)

- Input: `q`, 2–100 characters. Fired by htmx on `input changed delay:250ms`.
- The words are extracted in SQL with `[[:alnum:]]+` (after `unaccent`), so no `tsquery` syntax gets through. All but the last are joined with `&`, and the last gets `:*` (prefix match): `harry pot` → `harry & pot:*`. Input with no words gives a NULL query, which matches nothing.
- Same ranking as §4.1, `LIMIT 8`, returning title, first author, year and an "add" button.
- No typo fallback while typing; partial words would trigger too many fuzzy matches. Stopword-only input (`the`) returns nothing until more is typed.

## 6. Filters (FR-2)

### 6.1 Genres

About 20 curated genres, defined in `books/genres.py` as `key → (label, include patterns, exclude patterns)`. A book gets a genre when any of its subjects contains an include pattern as a whole word or phrase, and that subject contains no exclude pattern. The import stores the matching keys in `book.genres`.

| Key | Label | Include patterns | Exclude |
|---|---|---|---|
| `fantasy` | Fantasy | fantasy, magic, dragons, wizards | |
| `science-fiction` | Science fiction | science fiction, dystopias, space flight | |
| `mystery` | Mystery & detective | mystery, detective | |
| `thriller` | Thriller & suspense | thriller, thrillers, suspense | |
| `romance` | Romance | romance, love stories | |
| `historical-fiction` | Historical fiction | historical fiction, "fiction, historical" | |
| `horror` | Horror | horror, ghost stories | |
| `humor` | Humor | humorous, humor | |
| `children` | Children's | children's, juvenile | young adult |
| `young-adult` | Young adult | young adult | |
| `comics` | Comics & graphic novels | comic, comics, graphic novel(s) | |
| `classics` | Classics & literature | classics, english literature, american literature | |
| `biography` | Biography & memoir | biography, autobiography, memoir(s) | |
| `history` | History | history | fiction, criticism, natural history |
| `science` | Science & nature | science, nature, natural history, physics, biology | science fiction, political science, social science, military |
| `self-help` | Self-help & psychology | self-help, psychology, success | "(psychology)" qualifiers such as *loss (psychology)*, which tag themes on novels |
| `business` | Business & economics | business, economics, management, finance | |
| `philosophy-religion` | Philosophy & religion | philosophy, religion, christianity | |
| `poetry-drama` | Poetry & drama | poetry, drama, plays | |
| `arts-hobbies` | Cooking, art & hobbies | cooking, art, music, crafts | military |

- The UI shows the genres as a select list with book counts, computed once per import.
- `manage.py genre_report` shows books per genre and the most common matched subjects for each, computed from the current catalog's `subjects`. The 2026-11-08 run on the 50k catalog found the false matches now listed under Exclude (*history and criticism*, *political science*, *social science*, *military art and science*, *loss (psychology)*). See §6.1.1 for the resulting counts.

#### 6.1.1 Genre counts

`genre_report` on the 50k catalog, 2026-11-08, after the excludes above. A book can have several genres. 8,183 books (16%) have none, mostly literary fiction with only general subjects.

| Genre | Books | | Genre | Books |
|---|---|---|---|---|
| Children's | 11,728 | | Self-help & psychology | 2,009 |
| Romance | 11,640 | | Horror | 1,952 |
| History | 6,078 | | Humor | 1,851 |
| Fantasy | 5,120 | | Philosophy & religion | 1,744 |
| Mystery & detective | 4,442 | | Business & economics | 1,727 |
| Thriller & suspense | 3,312 | | Science & nature | 1,468 |
| Science fiction | 3,110 | | Cooking, art & hobbies | 1,425 |
| Biography & memoir | 3,091 | | Young adult | 1,367 |
| Historical fiction | 2,374 | | Poetry & drama | 1,285 |
| Classics & literature | 2,076 | | Comics & graphic novels | 1,245 |

### 6.2 Year range

- `year_from`, `year_to`: integers, 0–current year, with `year_from ≤ year_to`.
- Books without a year are excluded when either bound is set (71% of the catalog). The results header then says: "Books without a known year are hidden by the year filter."

### 6.3 Browse mode

With an empty `q` but a genre and/or a year set, the results are the filtered books ordered by `popularity DESC, id`. With an empty `q` and no filters, the page shows only the search box.

## 7. Results and paging (FR-3)

- 20 results per page. `page` is 1–50 and out-of-range values are clamped. Shown: "About N books", previous and next links.
- Each result: cover (`covers.openlibrary.org/b/id/{cover_id}-M.jpg`, `loading="lazy"`, `alt="Cover of {title}"`, the title set inside a cover-shaped placeholder when there's no cover or it fails to load), title linked to `/books/<id>`, authors, and year when known.
- The search form is a normal GET form: it works without JavaScript, and its URL can be bookmarked and shared. It doesn't use htmx. The only htmx partial for search is the autocomplete (§5), on the home page.
- Genre counts in the filter list are cached for an hour (Django's local-memory cache), since the catalog only changes on import.

## 8. Performance (NFR-1)

- **Put the Render service in Virginia (us-east),** the same region as Supabase (us-east-1). The current service is in Oregon, the default, which adds a cross-country round trip to every query. Render can't move a service, so this means recreating it from the blueprint with `region: virginia` in `render.yaml`. The URL changes, so `SITE_URL` must be updated.
- All search paths use indexes: GIN on `search`, GIN trigram on `search_text`, GIN on `genres`, B-tree on `first_publish_year`.
- `count(*) OVER ()` counts all matches for the "About N books" line. At 50k books this is cheap. If it becomes slow, show "more than 1,000" instead of an exact count.
- **Check:** the `measure-latency` workflow (system-design.md §10) times 13 typical searches, 5 autocomplete queries and 2 book pages against the deployed site from GitHub's servers. Search and autocomplete p95 must each be under 1 s. First run, 2026-11-09: p95 458 ms, which passes. The slowest query is `the` (~480 ms, see system-design.md §10).

## 9. Search test set

`eval/search_cases.json` holds 20 queries. Each one passes when its expected book (by work ID), an expected author, or simply any result shows up in the top 3. Each case also says whether the main search or the typo fallback should answer it.

| Covers | Queries |
|---|---|
| Plain titles | `harry potter`, `pride prejudice`, `sapiens`, `atomic habits`, `nineteen eighty-four`, `great gatsby`, `hunger games` |
| Ranking | `tolkien` → *The Hobbit*, not books about Tolkien; `dune` → *Dune*, not the box set |
| Authors | `orwell`, `stephen king`, `garcia marquez` (accent folding) |
| Stopwords | `to kill a mockingbird` (inside a title), `the` (nothing else), `it` (Stephen King's *It*) |
| Typos (fallback) | `hobit`, `harry poter`, `tolkein`, `atomic habbits` |
| Stemming | `orwel`: the English stemmer reduces "Orwell" to `orwel`, so the main search answers |

`python manage.py eval_search` runs the cases against the current catalog. It prints PASS or FAIL per query, with the actual top 3 for failures, and exits with an error if any case fails. Run it after each import and after any ranking change.

Result on 2026-11-09, 50k catalog: **20/20 passed.** *Frankenstein* was left out because it isn't in the catalog.

## 10. Decisions

Confirmed by the developer on 2026-11-08:

| # | Decision | Choice |
|---|---|---|
| 1 | Typo fallback (§4.2) | Included |
| 2 | Genre list (§6.1) | The 20 genres above, adjusted after checking against real subjects |
| 3 | Books without a year under a year filter (§6.2) | Excluded, with a note in the results |
| 4 | Render region (§8) | Recreate the service in Virginia, then update `SITE_URL` |

## 11. Requirements traceability

| Requirement | Where |
|---|---|
| FR-1 | §3 `search`, §4.1 |
| FR-2 | §6 |
| FR-3 | §7 |
| FR-4 | Not search; the detail page in system-design.md §3 |
| FR-5 | §4.3 |
| FR-6 | §5 |
| NFR-1 | §8 |
| NFR-5 | §5 word extraction, §6.2 validated integers, §7 clamped `page` |
| NFR-7 | §7 cover alt text, plain GET form |
