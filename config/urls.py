from django.urls import path, re_path

from books import views

urlpatterns = [
    path("", views.index, name="index"),
    path("search", views.search, name="search"),
    path("suggest", views.suggest, name="suggest"),
    path("recommendations", views.recommendations, name="recommendations"),
    path("explanations", views.explanations, name="explanations"),
    re_path(r"^books/(?P<book_id>OL\d+W)$", views.book_detail, name="book_detail"),
    path("healthz", views.healthz, name="healthz"),
]
