# Book Recommendation Site

Search an Open Library catalog and get recommendations from books you like, with LLM explanations. Django on Vercel, Postgres + pgvector on Supabase.

Docs: [requirements](docs/requirements.md) · [system design](docs/system-design.md) · [ranking](docs/recommendation-ranking.md)

## Local development

Requires Python 3.12+ and Docker.

```bash
docker run -d --name books-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=books -p 5432:5432 pgvector/pgvector:pg17
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
DEBUG=1 .venv/Scripts/python manage.py migrate
DEBUG=1 .venv/Scripts/python manage.py runserver
```

Without `DATABASE_URL`, settings use the local container above. Run tests with `DEBUG=1 python manage.py test`.

## Deploy

1. **Supabase:** create a project. Copy the **transaction pooler** connection string (port 6543) from *Connect*, and add `?sslmode=require`.
2. **Migrate** from your machine against Supabase:
   `DATABASE_URL="<pooler url>" DEBUG=1 python manage.py migrate`
3. **Vercel:** import the GitHub repo. Vercel detects Django from `manage.py`. Set environment variables:
   - `DATABASE_URL`: the pooler URL from step 1
   - `SECRET_KEY`: a long random string
4. Open `https://<project>.vercel.app/healthz`. It should return `ok`.
5. **Keep-alive:** in GitHub repo settings → *Secrets and variables* → *Actions* → *Variables*, add `SITE_URL=https://<project>.vercel.app`. The weekly workflow pings `/healthz` so Supabase doesn't pause the project.
