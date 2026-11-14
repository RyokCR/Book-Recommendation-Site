# Requirements — Book Recommendation Site

Status: Draft v0.1 · Last updated: 2026-10-11

## 1. Purpose & Scope

A public website where readers can search a catalog of book metadata and get book recommendations based on books they already like. Recommendations come from semantic vector embeddings. An LLM explains why each book was recommended.

This is a portfolio project. The goals are a working, deployable demo on free hosting and a clean showcase of embedding-based retrieval with LLM explanations.

### In scope (v1)
- Search the book catalog by metadata.
- View a book's details.
- Pick one or more books from the catalog as "books I like" and get recommendations.
- An LLM-written explanation for each recommendation.

### Out of scope (v1)
- User accounts, login, saved lists, recommendation history.
- Free-text taste descriptions ("dark sci-fi with unreliable narrators") and books outside the catalog.
- Non-English books and UI translation.
- Ratings, reviews, social features, purchasing/affiliate links.
- Admin UI. The catalog is loaded by an offline script.

## 2. Users & Use Cases

**Persona:** an anonymous visitor who wants to find their next book. No sign-up.

| ID   | User story |
|------|------------|
| UC-1 | As a visitor, I search for a book by title or author and see its details. |
| UC-2 | As a visitor, I pick a few books I liked and get a list of recommended books. |
| UC-3 | As a visitor, I read why each book was recommended so I can decide whether to try it. |

## 3. Functional Requirements

### 3.1 Catalog search
| ID    | Requirement |
|-------|-------------|
| FR-1  | The user can search the catalog by free-text query that matches title and author name. |
| FR-2  | The user can filter search results by subject/genre and by first publication year range. |
| FR-3  | Search results are paginated and show title, author(s), first publication year and cover (when available). |
| FR-4  | The user can open a book detail page with: title, author(s), description, subjects, first publication year, cover, and a link to the book on Open Library. |
| FR-5  | Search handles empty results with a clear "no books found" message. |

### 3.2 Recommendation input
| ID    | Requirement |
|-------|-------------|
| FR-6  | The user builds a "books I like" list by selecting books from the catalog (via search / autocomplete). |
| FR-7  | The list holds at least 1 and at most 5 books. |
| FR-8  | The user can remove books from the list before requesting recommendations. |
| FR-9  | The list exists only in the browser session. Nothing is stored on the server. |

### 3.3 Recommendation output
| ID    | Requirement |
|-------|-------------|
| FR-10 | The system returns the top 5 recommended books per page (see FR-19), ranked by a blend of overall similarity to the selected books and similarity to the closest single selected book. The exact method is in [recommendation-ranking.md](recommendation-ranking.md). |
| FR-11 | Recommendations never include the books the user selected as input. |
| FR-12 | Recommendations avoid near-duplicates (e.g. multiple entries of the same work) and by default show at most 2 books by the same author. Both rules apply across all recommendations shown so far, not just the current page. |
| FR-13 | Each recommendation shows the same summary fields as a search result and links to its detail page. |
| FR-18 | When 2 or more books are selected, each recommendation shows which selected book it is most similar to. This is computed from the embeddings, not by the LLM, and is hidden when the match is too weak. |
| FR-19 | The user can request more recommendations ("show more"). Each request returns the next 5 books in ranking order, excluding books already shown, and adds them below the existing list. The browser sends the already-shown IDs, so nothing is stored on the server (FR-9). When no candidates remain, or after a maximum number of pages, the UI says there are no more recommendations. |

### 3.4 Explanations
| ID    | Requirement |
|-------|-------------|
| FR-14 | Each recommendation has a short explanation (2–4 sentences) of why it matches the selected books, focused on the most similar selected book (FR-18) when one is shown. |
| FR-15 | Explanations may only use catalog metadata (descriptions, subjects, authors) of the input and recommended books. The LLM must not add, remove or reorder recommendations. |
| FR-16 | Explanations are streamed or loaded progressively. The recommendation list appears before the explanations finish. |
| FR-17 | If the LLM is unavailable, times out or hits its quota, recommendations still show, with a note that explanations are temporarily unavailable. |

## 4. Data Requirements

| ID    | Requirement |
|-------|-------------|
| DR-1  | The catalog source is the [Open Library data dumps](https://openlibrary.org/developers/dumps): works, authors and reading log. Covers come from the cover IDs on works, so the editions dump is not needed. |
| DR-2  | The catalog is a **subset** of Open Library, sized to fit the chosen free-hosting limits (database storage, vector storage, memory). The target size is set in the system design doc. |
| DR-3  | Only works with an English description and at least one subject are included. Without them, neither embeddings nor explanations are useful. |
| DR-4  | Works are chosen in order of a popularity signal (e.g. edition count, or Open Library ratings / reading-log counts) so the subset favors books users are likely to know. |
| DR-5  | Each catalog book stores at least: Open Library work ID, title, author name(s), description, subjects, first publication year, cover ID (optional). |
| DR-6  | Each book's embedding is built from its title, author, description and subjects. |
| DR-7  | Catalog import and embedding generation run as a repeatable offline script. Re-running it rebuilds the catalog from scratch. |
| DR-8  | The catalog is static between imports. There is no live sync with Open Library. |

## 5. Non-Functional Requirements

| ID     | Category | Requirement |
|--------|----------|-------------|
| NFR-1  | Performance | Search responds in < 1 s (p95) on the free tier. |
| NFR-2  | Performance | The recommendation list (without explanations) appears in < 2 s (p95). Explanations start appearing within 8 s (relaxed from 5 s on 2026-11-13 for a better-writing model, see system-design.md §5.1). |
| NFR-3  | Cost | Runs at $0/month: free-tier hosting, database, and LLM/embedding usage (free tier or low-cost model with a hard spending cap). |
| NFR-4  | Abuse protection | Recommendation requests, including each "show more" request, are rate-limited per client (e.g. IP), and a global daily LLM quota caps total cost. |
| NFR-5  | Security | API keys and secrets stay on the server and never reach the browser. User input is validated server-side (book IDs only for recommendations, with a bounded list of already-shown IDs for "show more", bounded query lengths for search). |
| NFR-6  | Privacy | No personal data is collected. Logs hold no more than request metadata needed for debugging and rate limiting. |
| NFR-7  | Accessibility | Pages are keyboard-navigable, use semantic HTML, have alt text on covers, and meet WCAG 2.1 AA contrast. |
| NFR-8  | Responsiveness | Usable on mobile (≥ 360 px wide) and desktop. |
| NFR-9  | Availability | Best-effort. Cold starts on free hosting are acceptable, and the UI shows a loading state during them. |
| NFR-10 | Maintainability | The project builds and runs locally with documented steps. Swapping the LLM or embedding provider is limited to one module. |

## 6. AI Quality & Evaluation

| ID    | Requirement |
|-------|-------------|
| AI-1  | A small hand-curated test set (~10–20 input sets with expected "reasonable" recommendations) is used to sanity-check retrieval quality and "most similar to" attributions and "show more" pages when embeddings, models or ranking parameters change. It includes mixed-genre input sets. |
| AI-2  | Explanations are spot-checked against the test set for grounding: no invented plot details, authors or titles. |
| AI-3  | Book metadata passed to the LLM is treated as data, not instructions. The prompt is structured so catalog text cannot change the LLM's task. |
| AI-4  | The models and prompt versions used are recorded in configuration so results are reproducible. |

## 7. Constraints & Assumptions

- **Approach is fixed:** semantic vector embeddings for retrieval, plus an LLM for explanations.
- **Free hosting only:** Render (Django app) + Supabase (Postgres + pgvector). Supabase's 500 MB database limit decides the catalog size (DR-2).
- **Server stack:** Python / Django.
- **English only**, for both catalog content and UI.
- **No accounts**, so there is no per-user personalization beyond the books selected in the current session.
- Open Library metadata quality varies (missing descriptions, noisy subjects). DR-3 is meant to reduce this.
- Built and maintained by a single developer.

## 8. Acceptance Criteria

v1 is done when:
1. A visitor can find a known popular book by title or author and open its detail page (FR-1–FR-5).
2. A visitor can select 1–5 books and receive 5 recommendations that exclude the inputs, each showing its most similar input book where applicable, and can load more recommendations without repeats (FR-6–FR-13, FR-18, FR-19).
3. Every recommendation shows a grounded explanation, or a clear fallback message when the LLM is unavailable (FR-14–FR-17).
4. The site is deployed on free hosting at $0/month with rate limiting active (NFR-3, NFR-4).
5. The AI test set has been run, and its results are noted in the repo (AI-1, AI-2).

## 9. Open Questions

| #  | Question |
|----|----------|
| Q1 | ~~Which free hosting platform(s)?~~ **Resolved (2026-10-11):** Django app on Vercel (Hobby, zero-config Django support) + Supabase free tier (Postgres + pgvector, 500 MB) for catalog and vectors. Catalog size target follows from the 500 MB limit (DR-2) — sized in the system design doc. Risks to validate early: streaming responses on Vercel's Python runtime (FR-16), Supabase pausing after 7 days idle (NFR-9). Fallback host: Render free tier. **Changed (2026-10-16):** hosting moved to **Render** free tier. Vercel sign-up was blocked (account locked after SMS verification, which isn't available in the developer's country). Render runs Django as a normal long-running server (gunicorn + WhiteNoise); the trade-off is that it sleeps after 15 minutes idle and takes about a minute to wake (NFR-9). Netlify (no Python runtime) and Hugging Face Spaces (Docker Spaces need a paid plan) were also rejected. |
| Q2 | ~~Which popularity signal decides which works go in the subset (DR-4)?~~ **Resolved (2026-10-11):** Open Library reading-log count (entries per work across all shelves), applied after the DR-3 filter. Take the top N that fit the size limit, with ties broken by work ID so imports are repeatable. Rejected: edition count (favors heavily reprinted classics and needs the large editions dump) and ratings (too sparse). Reading-log dump format verified 2026-11-04 (`ol_dump_reading-log_<date>.txt.gz`: work key, edition key, shelf, date). |
| Q3 | ~~Which embedding model and LLM provider fit the $0 budget (NFR-3)?~~ **Resolved (2026-10-11):** Embeddings: a local open-source model (e.g. `all-MiniLM-L6-v2`, 384 dimensions) run only during the offline import (DR-7), at no cost. LLM: Groq free tier, with all 5 explanations generated in one call per request. Called through the `openai` Python SDK with a configurable `base_url`, so switching to Gemini, OpenRouter or OpenAI is a config change (NFR-10). ChatGPT was rejected: subscriptions don't include API access, and the OpenAI API is pay-as-you-go. Paid OpenAI with prepaid credits stays a fallback under NFR-3's spending-cap clause. Quota limits are covered by FR-17 and NFR-4. Groq free-tier limits verified 2026-10-11: tokens/day binds first (200K for `gpt-oss-120b`, ~65–80 explanation calls/day). **Changed (2026-11-13):** Groq refuses sign-ups from the developer's country, so the LLM is now **Cloudflare Workers AI** (free plan, 10,000 neurons a day, about 100–140 explanation calls), still with `gpt-oss-120b`, called with the standard library instead of the `openai` SDK. Also checked: GitHub Models (retired July 30, 2026); Gemini's free tier (its terms allow only paid services for users in the EEA, Switzerland and the UK, so European visitors would get no explanations); OpenRouter's free models (50 requests a day); Mistral (needs phone verification); Cerebras (trial only). See system-design.md §5. |
| Q4 | ~~Should explanations also mention which of the input books each recommendation is most similar to?~~ **Resolved (2026-10-11):** Yes. Candidates are gathered per input book and from the average vector, then ranked by a blend of mean and max similarity. The input book with the max similarity is the attribution (FR-18). See [recommendation-ranking.md](recommendation-ranking.md). |
| Q5 | ~~Should users be able to refresh or "show more" recommendations beyond the top 5?~~ **Resolved (2026-10-11):** Yes, via "show more" (FR-19). It takes the next 5 from the same ranking, with already-shown IDs sent by the browser. "Refresh" means the same thing: show 5 not seen yet. No random reshuffling. See [recommendation-ranking.md](recommendation-ranking.md) §8.
