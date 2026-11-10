# Run after the code using book_embedding_half_hnsw is deployed (see 0003).
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("books", "0003_book_embedding_half_hnsw"),
    ]

    operations = [
        migrations.RemoveIndex(model_name="book", name="book_embedding_hnsw"),
    ]
