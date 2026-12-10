# Book Recommendation Site

[English](README.md) · **Español**

Elige hasta cinco libros que te gusten y recibe recomendaciones de un catálogo de 50.000 libros de Open Library. Un LLM escribe una breve explicación de cada recomendación. Todo funciona en planes gratuitos, a 0 $/mes.

**Demo en vivo:** https://book-recommendations-jntz.onrender.com
(Funciona en el plan gratuito de Render, así que la primera visita tras 15 minutos de inactividad tarda alrededor de un minuto mientras el servidor arranca).

## Funcionalidades

- **Búsqueda** por título y/o autor. Los resultados se ordenan por relevancia y popularidad, ignoran los acentos, toleran erratas y se pueden filtrar por género y año de publicación.
- **Lista "libros que me gustan":** el autocompletado muestra los libros que coinciden mientras escribes, cada uno con un botón para añadirlo.
- **Recomendaciones** a partir de esos 1–5 libros. Cada resultado indica a cuál de tus libros se parece más, y "mostrar más" carga los cinco siguientes.
- **Explicaciones:** cada recomendación tiene 2–4 frases sobre por qué encaja, escritas solo con los datos del catálogo. Las explicaciones se cargan después de la lista, así que la lista nunca espera al LLM. Si el LLM no está disponible o se agota la cuota, las recomendaciones se muestran igualmente.
- **Sin cuentas y sin seguimiento.** Tu lista vive en la sesión del navegador.

## Cómo funciona

1. **Importación offline** (GitHub Actions): lee en streaming los volcados de Open Library (~4,7 GB), se queda con las 50.000 obras más leídas que tienen descripción en inglés y calcula el embedding de cada una (título, autores, temas, descripción) con `all-MiniLM-L6-v2`. Los libros y sus vectores van a una sola tabla de Postgres.
2. **La búsqueda** usa la búsqueda de texto completo de Postgres, con un respaldo por trigramas para las erratas.
3. **Las recomendaciones** lanzan consultas de vecinos más cercanos en pgvector (HNSW) para cada libro elegido y para su media. Después puntúan a los candidatos tanto por la similitud global como por la similitud con el libro elegido más cercano, más un pequeño impulso por popularidad. Unas reglas descartan las ediciones de tus propios libros y limitan los resultados a dos por autor.
4. **Las explicaciones** las genera `gpt-oss-120b` en el plan gratuito de Cloudflare Workers AI. Una cuota diaria mantiene el uso dentro de lo gratuito, y las peticiones tienen un límite por IP.

No se ejecuta ningún modelo de embeddings en tiempo de petición, así que el servicio web cabe en los 512 MB gratuitos de Render.

| | |
|---|---|
| Web | Django 6.1, plantillas renderizadas en el servidor + htmx (sin paso de build de JS) |
| Base de datos | Supabase Postgres + pgvector (plan gratuito, ~245 MB usados de 500 MB) |
| Hosting | Servicio web gratuito de Render, gunicorn + WhiteNoise |
| LLM | Cloudflare Workers AI, `gpt-oss-120b`, llamado con la biblioteca estándar (sin SDK) |
| Tareas | GitHub Actions: importación del catálogo, keep-alive de Supabase, medición de latencia |

## Documentos de diseño

El diseño se escribió antes que el código y se mantiene al día con él. Los documentos están en inglés:

- [Requirements](docs/requirements.md): requisitos funcionales, de datos, no funcionales y de IA (los identificadores FR-, DR-, NFR- y AI- aparecen en todo el código)
- [System design](docs/system-design.md): arquitectura, modelo de datos, endpoints, importación, dimensionamiento, riesgos
- [Recommendation ranking](docs/recommendation-ranking.md): conjunto de candidatos, puntuación combinada, atribución
- [Search design](docs/search-design.md): ranking de texto completo, respaldo para erratas, géneros, autocompletado
- [Eval results](docs/eval-results.md): recomendaciones y explicaciones del conjunto de prueba, revisadas en busca de alucinaciones

## Desarrollo local

Requiere Python 3.13 y una base de datos Postgres con pgvector: el proyecto de Supabase o un contenedor local de Docker.

Crea `.env.local` en la raíz del repositorio (ignorado por git; la configuración lo carga automáticamente):

```
DEBUG=1
DATABASE_URL=postgresql://postgres.<ref>:<password>@<region>.pooler.supabase.com:6543/postgres?sslmode=require
LLM_API_KEY=<Cloudflare API token with Workers AI permission>
```

`DATABASE_URL` es la URL del pooler de Supabase (*Connect → Direct → URI*). El puerto 6543 es el transaction pooler, el mismo que usa el sitio desplegado. El puerto 5432 (session pooler) también funciona donde la red lo permite; algunas redes lo bloquean.

Sin `LLM_API_KEY` el sitio funciona, pero las tarjetas de recomendación indican que las explicaciones no están disponibles.

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
.venv/Scripts/python manage.py migrate
.venv/Scripts/python manage.py test --keepdb
.venv/Scripts/python manage.py runserver
```

`--keepdb` reutiliza la base de datos `test_postgres`. A través del pooler, Django no puede borrarla entre ejecuciones porque el pooler mantiene una conexión abierta con ella.

Sin `DATABASE_URL`, la configuración usa un contenedor local de Docker:
`docker run -d --name books-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=books -p 5432:5432 pgvector/pgvector:pg17`

**El catálogo empieza vacío.** `migrate` crea las tablas pero no carga ningún libro, así que en una base de datos nueva la búsqueda no devuelve nada. Apunta `DATABASE_URL` a una base de datos que ya tenga el catálogo, o carga uno (paso 3 del despliegue, más abajo). La importación también se puede ejecutar en local: `pip install -r requirements-import.txt`, descarga los tres volcados de `archive.org/download/ol_dump_<date>/` y ejecuta `python manage.py import_catalog --dump-dir <dir> --dump-date <date> --size 200`. Incluso un catálogo pequeño necesita los volcados completos, porque los libros se eligen por el número de lecturas registradas.

**Evaluación:** después de una importación o de un cambio en el ranking, ejecuta los conjuntos de prueba de búsqueda y de recomendaciones:

```bash
.venv/Scripts/python manage.py eval_search
.venv/Scripts/python manage.py eval_recs            # añade --explain para llamar también al LLM
```

## Despliegue

1. **Supabase:** crea un proyecto. Copia la URI del **transaction pooler** (puerto 6543) desde *Connect → Direct* y añade `?sslmode=require`.
2. **Migra** desde tu máquina contra Supabase: `python manage.py migrate` con `.env.local` configurado como arriba.
3. **Carga el catálogo:** añade `DATABASE_URL` como secreto de GitHub Actions (*Settings → Secrets and variables → Actions → Secrets*) y ejecuta *Actions → import-catalog → Run workflow* con `catalog_size` a `50000` (el valor por defecto, 200, es para pruebas rápidas). Descarga unos 4,7 GB de volcados de Open Library (se guardan en caché entre ejecuciones) y carga los libros con sus embeddings.
4. **Cloudflare Workers AI:** en el plan gratuito, crea un token de API con permiso de Workers AI. No añadas nunca un método de pago a la cuenta: eso es lo que mantiene el sitio a 0 $. El `LLM_BASE_URL` por defecto de `config/settings.py` apunta a la cuenta del despliegue original, así que para un despliegue nuevo añade `LLM_BASE_URL=https://api.cloudflare.com/client/v4/accounts/<your account id>/ai/v1` en la pestaña *Environment* del servicio de Render después del paso 5.
5. **Render:** *New → Blueprint* y elige este repositorio de GitHub. Render lee `render.yaml` y crea un servicio web gratuito. Cuando lo pida, introduce `DATABASE_URL` (la URI del pooler del paso 1) y `LLM_API_KEY` (el token del paso 4). `SECRET_KEY` se genera automáticamente.
6. Abre `https://<service>.onrender.com/healthz`. Debería devolver `ok`. La primera visita tras 15 minutos de inactividad tarda alrededor de un minuto mientras el servicio arranca.
7. **Keep-alive de Supabase:** en los ajustes del repositorio de GitHub → *Secrets and variables* → *Actions* → *Variables*, añade `SITE_URL=https://<service>.onrender.com`. El workflow hace ping a `/healthz` dos veces por semana para que Supabase no pause el proyecto tras 7 días sin actividad en la base de datos. El workflow manual *measure-latency* usa la misma variable para medir los tiempos del sitio en vivo (NFR-1, NFR-2).
