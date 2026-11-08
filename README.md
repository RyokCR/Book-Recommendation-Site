# Book Recommendation Site

Search an Open Library catalog and get recommendations from books you like, with LLM explanations. Django on Render, Postgres + pgvector on Supabase.

Docs: [requirements](docs/requirements.md) · [system design](docs/system-design.md) · [ranking](docs/recommendation-ranking.md) · [search](docs/search-design.md)

## Local development

Requires Python 3.12+ and a Postgres database with pgvector: either the Supabase project or a local Docker container.

Create `.env.local` in the repo root (git-ignored; settings load it automatically):

```
DEBUG=1
DATABASE_URL=postgresql://postgres.<ref>:<password>@<region>.pooler.supabase.com:6543/postgres?sslmode=require
```

This is Supabase's pooler URL (*Connect → Direct → URI*). Port 6543 is the transaction pooler, the same one the deployed site uses. Port 5432 (session pooler) also works where the network allows it; some networks block it.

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
3. **Render:** *New → Blueprint*, pick this GitHub repo. Render reads `render.yaml` and creates a free web service. When asked, enter `DATABASE_URL` (the pooler URI from step 1). `SECRET_KEY` is generated automatically.
4. Open `https://<service>.onrender.com/healthz`. It should return `ok`. The first visit after 15 minutes idle takes about a minute while the service wakes up.
5. **Supabase keep-alive:** in GitHub repo settings → *Secrets and variables* → *Actions* → *Variables*, add `SITE_URL=https://<service>.onrender.com`. The workflow pings `/healthz` twice a week so Supabase doesn't pause the project after 7 days without database activity.
