# Book Recommendation Site

Portfolio project: search an Open Library catalog and get book recommendations from books you like, with an LLM explaining each one. Must run at $0/month.

## Read before changing behaviour

The design is written down; code follows the docs, and the docs get updated in the same change when the design changes.

- `docs/requirements.md`: requirements (FR-, DR-, NFR-, AI- IDs) and resolved questions Q1–Q5 with reasoning.
- `docs/system-design.md`: architecture, DB entities, endpoints, import, sizing (§7), config, risks.
- `docs/recommendation-ranking.md`: candidate pool and blended mean/max scoring, attribution, "show more".
- `docs/search-design.md`: full-text search, ranking, typo fallback, genres, autocomplete.

Reference requirement IDs (e.g. `FR-12`, `DR-3`) in docstrings and comments where code implements them.

## Stack

- Django 6.1, one app `books`. Django templates + htmx. No JSON API, no JS build step.
- Postgres + pgvector on **Supabase** free tier (500 MB, pauses after 7 days without DB activity).
- Hosted on **Render** free tier (gunicorn + WhiteNoise, `render.yaml`). Sleeps after 15 min idle.
- Embeddings: `all-MiniLM-L6-v2` (384 dims), computed **only** during the offline import. No embedding at request time.
- LLM for explanations: Cloudflare Workers AI free plan, `gpt-oss-120b`, via its OpenAI-compatible endpoint with stdlib HTTP (system-design §5). The Cloudflare account must never get a payment method: that's what guarantees $0.

## Layout

- `config/settings.py`: reads env vars, plus `.env.local` (git-ignored) for local development.
- `books/models.py`: `Book` (the whole catalog, one table) and `UsageCounter` (rate limits).
- `books/catalog.py`: dump parsing, selection, dedupe and the catalog load. Pure functions, testable without torch.
- `books/management/commands/import_catalog.py`: the import command (needs `requirements-import.txt`).
- `books/search.py`: search form validation and the search queries (docs/search-design.md §4–§7).
- `books/templates/books/index.html`: home page with the "books I like" panel and its inline JavaScript (system-design §4.4).
- `books/static/books/htmx.min.js`: htmx 2.0.4, vendored (no CDN, no build step).
- `books/genres.py`: the curated genres. `manage.py genre_report` shows how they classify the catalog.
- `eval/search_cases.json` + `manage.py eval_search`: the search test set. Run it after imports and ranking changes.
- `books/recommend.py`: recommendation SQL and the pure `rank()` function (docs/recommendation-ranking.md).
- `books/explain.py`: LLM explanations (system-design §5): prompt, reply parsing, the Workers AI call and the daily neuron quota. The only provider-specific module.
- `books/ratelimit.py`: per-IP rate limit on `POST /recommendations` (NFR-4), counted in `usage_counter`.
- `eval/rec_cases.json` + `manage.py eval_recs`: the recommendation test set (AI-1). Run it after imports and ranking changes.
- `books/tests.py`: all tests.
- `.github/workflows/import-catalog.yml`: runs the import on GitHub Actions (manual **Run workflow**).
- `.github/workflows/supabase-keep-alive.yml`: pings `/healthz` twice a week so Supabase doesn't pause.
- `.github/workflows/measure-latency.yml`: times the live site from GitHub's servers (NFR-1/NFR-2), manual **Run workflow**.

## Commands

```bash
python manage.py test --keepdb      # --keepdb is required: through the Supabase pooler, Django can't drop the test DB
python manage.py migrate
python manage.py runserver
```

The catalog import is not run locally. It runs on GitHub Actions, which downloads ~4.7 GB of dumps from archive.org (cached between runs), with `catalog_size` = 50000 (system-design §7).

## Database rules

- Connect through Supabase's **transaction pooler** (port 6543). Keep `DISABLE_SERVER_SIDE_CURSORS = True`.
- The catalog is static between imports. Column changes that derive from dump data (e.g. `search`) are filled by the import, not by data migrations.
- `unaccent()` isn't immutable, so values using it are computed at import, not as generated columns or expression indexes.
- Stay within the size budget: ~350 MB target out of 500 MB. Current: ~245 MB for 50k books after the half-precision index (2026-11-10).

## Conventions

- Prefer the simplest thing that meets the requirement. Mark deliberate shortcuts with a `ponytail:` comment that names the limit and the upgrade path.
- No new runtime dependency when a few lines of stdlib will do. Import-only dependencies go in `requirements-import.txt`.
- Secrets live only in Render env vars, GitHub secrets and `.env.local`. Never commit them.
- `README.es.md` is the Spanish translation of `README.md`: update both in the same change.
- Commit only when asked. Work on a branch for features; `main` is what Render deploys.
