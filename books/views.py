from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from pgvector.django import MaxInnerProduct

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
    list(Book.objects.order_by(MaxInnerProduct("embedding", [0.0] * 384)).values_list("id")[:1])
    return HttpResponse("ok", content_type="text/plain")
