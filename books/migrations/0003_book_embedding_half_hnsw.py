# Adds the half-precision HNSW index next to the old one, so the live site keeps an index while the code
# that queries the new one deploys. 0004 drops the old index afterwards.
import django.contrib.postgres.indexes
import django.db.models.functions.comparison
import pgvector.django.halfvec
import pgvector.django.indexes
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("books", "0002_search_fields"),
    ]

    operations = [
        # The default (32 MB) is smaller than the graph, which makes the build much slower. LOCAL: this migration only.
        migrations.RunSQL("SET LOCAL maintenance_work_mem = '96MB'", migrations.RunSQL.noop),
        migrations.AddIndex(
            model_name="book",
            index=pgvector.django.indexes.HnswIndex(
                django.contrib.postgres.indexes.OpClass(
                    django.db.models.functions.comparison.Cast(
                        "embedding", pgvector.django.halfvec.HalfVectorField(dimensions=384)
                    ),
                    name="halfvec_ip_ops",
                ),
                name="book_embedding_half_hnsw",
            ),
        ),
    ]
