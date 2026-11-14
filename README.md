# Book Recommendation Site

Search an Open Library catalog and get recommendations from books you like, with LLM explanations. Django on Render, Postgres + pgvector on Supabase.

Docs: [requirements](docs/requirements.md) · [system design](docs/system-design.md) · [ranking](docs/recommendation-ranking.md) · [search](docs/search-design.md)

## Local development

Requires Python 3.12+ and a Postgres database with pgvector: either the Supabase project or a local Docker container.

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

## Deploy

1. **Supabase:** create a project. Copy the **transaction pooler** URI (port 6543) from *Connect → Direct*, and add `?sslmode=require`.
2. **Migrate** from your machine against Supabase: `python manage.py migrate` with `.env.local` set up as above.
3. **Load the catalog:** add `DATABASE_URL` as a GitHub Actions secret (*Settings → Secrets and variables → Actions → Secrets*), then run *Actions → import-catalog → Run workflow* with `catalog_size` set to `50000` (the default, 200, is for quick tests). It downloads about 4.7 GB of Open Library dumps (cached between runs) and loads the books with their embeddings.
4. **Cloudflare Workers AI:** on the free plan, create an API token with Workers AI permission. Never add a payment method to the account: that's what keeps the site at $0. The default `LLM_BASE_URL` in `config/settings.py` points at the original deployment's account, so for a new deployment add `LLM_BASE_URL=https://api.cloudflare.com/client/v4/accounts/<your account id>/ai/v1` in the Render service's *Environment* tab after step 5.
5. **Render:** *New → Blueprint*, pick this GitHub repo. Render reads `render.yaml` and creates a free web service. When asked, enter `DATABASE_URL` (the pooler URI from step 1) and `LLM_API_KEY` (the token from step 4). `SECRET_KEY` is generated automatically.
6. Open `https://<service>.onrender.com/healthz`. It should return `ok`. The first visit after 15 minutes idle takes about a minute while the service wakes up.
7. **Supabase keep-alive:** in GitHub repo settings → *Secrets and variables* → *Actions* → *Variables*, add `SITE_URL=https://<service>.onrender.com`. The workflow pings `/healthz` twice a week so Supabase doesn't pause the project after 7 days without database activity. The manual *measure-latency* workflow uses the same variable to time the live site (NFR-1, NFR-2).
