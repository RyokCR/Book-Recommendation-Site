from django.http import HttpResponse
from django.shortcuts import render
from pgvector.django import MaxInnerProduct

from .models import Book


def index(request):
    return render(request, "books/index.html")


def healthz(request):
    # Touches the book table and pgvector, so the keep-alive ping counts as DB activity
    # and a broken pooler/extension setup shows up here first.
    list(Book.objects.order_by(MaxInnerProduct("embedding", [0.0] * 384)).values_list("id")[:1])
    return HttpResponse("ok", content_type="text/plain")
