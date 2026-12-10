# Book Recommendation Site

**English** · [Español](README.es.md)

Pick up to five books you like and get recommendations from a 50,000-book Open Library catalog. An LLM writes a short explanation for each pick. Everything runs on free tiers, at $0/month.

**Live demo:** https://book-recommendations-jntz.onrender.com
(It runs on Render's free tier, so the first visit after 15 minutes idle takes about a minute while the server wakes up.)

## Features

- **Search** by title and/or author. Results are ranked by relevance and popularity, ignore accents, tolerate typos, and can be filtered by genre and publication year.
- **"Books I like" list:** autocomplete shows matching books as you type, each with an add button.
- **Recommendations** from those 1–5 books. Each result shows which of your books it is closest to, and "show more" loads the next five.
- **Explanations:** each recommendation gets 2–4 sentences on why it matches, written from the catalog data only. Explanations load after the list, so the list never waits for the LLM. If the LLM is down or over quota, the recommendations still show.
- **No accounts and no tracking.** Your list lives in the browser session.

## How it works

1. **Offline import** (GitHub Actions): streams the Open Library dumps (~4.7 GB), keeps the 50k most-read works that have an English description, and embeds each one (title, authors, subjects, description) with `all-MiniLM-L6-v2`. Books and vectors go into one Postgres table.
2. **Search** uses Postgres full-text search, with a trigram fallback for typos.
3. **Recommendations** run nearest-neighbour queries in pgvector (HNSW) for each selected book and for their average. Then they score candidates on both overall similarity and similarity to the closest single book, plus a small popularity boost. Rules drop editions of your own books and limit results to two per author.
4. **Explanations** come from `gpt-oss-120b` on Cloudflare Workers AI's free plan. A daily quota keeps usage inside the free allowance, and requests are rate-limited per IP.

No embedding model runs at request time, so the web service fits in Render's free 512 MB.

| | |
|---|---|
| Web | Django 6.1, server-rendered templates + htmx (no JS build step) |
| Database | Supabase Postgres + pgvector (free tier, ~245 MB of 500 MB used) |
| Hosting | Render free web service, gunicorn + WhiteNoise |
| LLM | Cloudflare Workers AI, `gpt-oss-120b`, called with the stdlib (no SDK) |
| Jobs | GitHub Actions: catalog import, Supabase keep-alive, latency check |

## Design docs

The design was written before the code and is kept up to date with it:

- [Requirements](docs/requirements.md): functional, data, non-functional and AI requirements (FR-, DR-, NFR-, AI- IDs referenced throughout the code)
- [System design](docs/system-design.md): architecture, data model, endpoints, import, sizing, risks
- [Recommendation ranking](docs/recommendation-ranking.md): candidate pool, blended scoring, attribution
- [Search design](docs/search-design.md): full-text ranking, typo fallback, genres, autocomplete
- [Eval results](docs/eval-results.md): recommendations and explanations for the test set, reviewed for hallucinations

## Local development

Requires Python 3.13 and a Postgres database with pgvector: either the Supabase project or a local Docker container.

Create `.env.local` in the repo root (git-ignored; settings load it automatically):

```
DEBUG=1
DATABASE_URL=postgresql://postgres.<ref>:<password>@<region>.pooler.supabase.com:6543/postgres?sslmode=require
LLM_API_KEY=<Cloudflare API token with Workers AI permission>
```

`DATABASE_URL` is Supabase's pooler URL (*Connect → Direct → URI*). Port 6543 is the transaction pooler, the same one the deployed site uses. Port 5432 (session pooler) also works where the network allows it; some networks block it.

Without `LLM_API_KEY` the site still works, but recommendation cards say explanations are unavailable.

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
.venv/Scripts/python manage.py migrate
.venv/Scripts/python manage.py test --keepdb
.venv/Scripts/python manage.py runserver
```

`--keepdb` reuses the `test_postgres` database. Through the pooler, Django can't drop it between runs because the pooler keeps a connection to it open.

Without `DATABASE_URL`, settings fall back to a local Docker container:
`docker run -d --name books-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=books -p 5432:5432 pgvector/pgvector:pg17`

**The catalog starts empty.** `migrate` creates the tables but loads no books, so search returns nothing on a fresh database. Either point `DATABASE_URL` at a database that already has the catalog, or load one (deploy step 3 below). The import can also run locally: `pip install -r requirements-import.txt`, download the three dumps from `archive.org/download/ol_dump_<date>/`, then run `python manage.py import_catalog --dump-dir <dir> --dump-date <date> --size 200`. Even a small catalog needs the full dumps, because books are picked by reading-log counts.

**Evaluation:** after an import or a ranking change, run the search and recommendation test sets:

```bash
.venv/Scripts/python manage.py eval_search
.venv/Scripts/python manage.py eval_recs            # add --explain to also call the LLM
```

## Deploy

1. **Supabase:** create a project. Copy the **transaction pooler** URI (port 6543) from *Connect → Direct*, and add `?sslmode=require`.
2. **Migrate** from your machine against Supabase: `python manage.py migrate` with `.env.local` set up as above.
3. **Load the catalog:** add `DATABASE_URL` as a GitHub Actions secret (*Settings → Secrets and variables → Actions → Secrets*), then run *Actions → import-catalog → Run workflow* with `catalog_size` set to `50000` (the default, 200, is for quick tests). It downloads about 4.7 GB of Open Library dumps (cached between runs) and loads the books with their embeddings.
4. **Cloudflare Workers AI:** on the free plan, create an API token with Workers AI permission. Never add a payment method to the account: that's what keeps the site at $0. The default `LLM_BASE_URL` in `config/settings.py` points at the original deployment's account, so for a new deployment add `LLM_BASE_URL=https://api.cloudflare.com/client/v4/accounts/<your account id>/ai/v1` in the Render service's *Environment* tab after step 5.
5. **Render:** *New → Blueprint*, pick this GitHub repo. Render reads `render.yaml` and creates a free web service. When asked, enter `DATABASE_URL` (the pooler URI from step 1) and `LLM_API_KEY` (the token from step 4). `SECRET_KEY` is generated automatically.
6. Open `https://<service>.onrender.com/healthz`. It should return `ok`. The first visit after 15 minutes idle takes about a minute while the service wakes up.
7. **Supabase keep-alive:** in GitHub repo settings → *Secrets and variables* → *Actions* → *Variables*, add `SITE_URL=https://<service>.onrender.com`. The workflow pings `/healthz` twice a week so Supabase doesn't pause the project after 7 days without database activity. The manual *measure-latency* workflow uses the same variable to time the live site (NFR-1, NFR-2).
