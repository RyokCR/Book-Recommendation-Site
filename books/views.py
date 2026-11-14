import re

from django.db import connection
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from books import explain, ratelimit, recommend
from books import search as catalog_search
from books.genres import GENRES

from .models import Book


def index(request):
    return render(request, "books/index.html", {"form": catalog_search.SearchForm()})


def search(request):
    """GET /search (FR-1–FR-3, FR-5). A plain GET form: works without JavaScript and is bookmarkable."""
    form = catalog_search.SearchForm(request.GET)
    result, filters = None, {}
    if form.is_valid():
        filters = {k: form.cleaned_data[k] for k in ("q", "genre", "year_from", "year_to")}
        result = catalog_search.search(**filters, page=form.cleaned_data["page"])
    counts = catalog_search.genre_counts()
    form.fields["genre"].choices = [("", "Any genre")] + [
        (key, f"{label} ({counts.get(key, 0):,})") for key, (label, _, _) in GENRES.items()
    ]
    page = form.cleaned_data.get("page", 1) if form.is_valid() else 1
    return render(
        request,
        "books/search.html",
        {
            "form": form,
            "result": result,
            "searched": bool(filters and any(v not in ("", None) for v in filters.values())),
            "year_filter": bool(filters.get("year_from") is not None or filters.get("year_to") is not None),
            "page": page,
            "has_next": bool(result and not result.fuzzy and page * catalog_search.PAGE_SIZE < result.total
                             and page < catalog_search.MAX_PAGE),
            "query_string": _query_without_page(request),
        },
    )


def suggest(request):
    """GET /suggest (FR-6, search-design §5): htmx partial with up to 8 matches, each with an "add" button."""
    q = request.GET.get("q", "").strip()
    searched = 2 <= len(q) <= 100
    books = catalog_search.suggest(q) if searched else []
    return render(request, "books/_suggestions.html", {"books": books, "searched": searched})


_WORK_ID = re.compile(r"OL\d+W")


def _work_ids(request, name, most):
    """Deduplicated work IDs from a POST list, or None when malformed or too many (NFR-5)."""
    ids = list(dict.fromkeys(request.POST.getlist(name)))
    return ids if len(ids) <= most and all(_WORK_ID.fullmatch(i) for i in ids) else None


@require_POST
def recommendations(request):
    """POST /recommendations (FR-7, FR-10–FR-13, FR-18, FR-19): one page of cards plus "show more".

    `exclude` holds the books already shown; the ranking reruns without them (recommendation-ranking §8).
    """
    seeds = _work_ids(request, "seed", 5)
    exclude = _work_ids(request, "exclude", recommend.TOP_N * recommend.MAX_PAGES)
    if not seeds or exclude is None or set(seeds) & set(exclude):
        return _rec_error(request, "Choose between 1 and 5 books first.", 400)
    if not ratelimit.allow(request):
        return _rec_error(request, "Too many requests. Try again in a minute.", 429)
    result = recommend.recommend(seeds, exclude)
    if len(result.seeds) != len(seeds):
        return _rec_error(request, "Some of the chosen books aren't in the catalog. Remove them and try again.", 400)
    return render(request, "books/_recommendations.html", {
        "result": result,
        # (recommendation, title of the closest chosen book or None): "Most similar to" (FR-18)
        "items": [(r, result.seeds[r.best_seed] if r.attributed else None) for r in result.items],
        "seeds": seeds,
        "shown": exclude + [r.book["id"] for r in result.items],
        "start": len(exclude) + 1,
    })


@require_POST
def explanations(request):
    """POST /explanations (FR-14–FR-17): fills each card's explanation placeholder (htmx out-of-band swaps).

    Fired by the cards' page once it has loaded (FR-16). Counts toward the per-IP limit (NFR-4).
    Any refusal or failure gives every card the fallback text (FR-17), never an empty placeholder.
    """
    seeds = _work_ids(request, "seed", 5)
    recs = _work_ids(request, "rec", recommend.TOP_N) or []
    status = 200
    if not seeds or not recs or set(seeds) & set(recs):
        status = 400
    elif not ratelimit.allow(request):
        status = 429
    texts = explain.explain(seeds, recs) if status == 200 else dict.fromkeys(recs)
    return render(request, "books/_explanations.html", {"texts": texts.items()}, status=status)


def _rec_error(request, message, status):
    return render(request, "books/_rec_error.html", {"message": message}, status=status)


def _query_without_page(request):
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


def book_detail(request, book_id):
    """GET /books/<id> (FR-4)."""
    book = get_object_or_404(Book.objects.defer("embedding", "search", "search_text"), id=book_id)
    genres = [GENRES[g][0] for g in book.genres if g in GENRES]
    return render(request, "books/book_detail.html", {"book": book, "genres": genres})


def healthz(request):
    # Touches the book table and pgvector, so the keep-alive ping counts as DB activity
    # and a broken pooler/extension setup shows up here first.
    with connection.cursor() as cursor:  # same expression as the HNSW index (models.py), so it uses it
        cursor.execute("SELECT id FROM book ORDER BY embedding::halfvec(384) <#> %s::halfvec(384) LIMIT 1", [str([0.0] * 384)])
    return HttpResponse("ok", content_type="text/plain")
