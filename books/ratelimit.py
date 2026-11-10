"""Per-IP rate limit on recommendation requests (NFR-4; system-design §2.2, §3)."""

import hashlib
import random

from django.conf import settings
from django.db import connection
from django.utils import timezone


def client_ip(request):
    # Render sits behind Cloudflare, which sets True-Client-IP. Render only appends to X-Forwarded-For,
    # so its first entry is whatever the client sent and can't be trusted. REMOTE_ADDR: local runs.
    return request.META.get("HTTP_TRUE_CLIENT_IP") or request.META.get("REMOTE_ADDR", "")


def allow(request):
    """Count this request in the client's current minute; False once it's over RATE_LIMIT_PER_MIN.

    The key is a salted hash, so raw IPs are never stored (NFR-6). SECRET_KEY is the salt.
    """
    key = "ip:" + hashlib.sha256(f"{settings.SECRET_KEY}|{client_ip(request)}".encode()).hexdigest()
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO usage_counter (key, window_start, count) VALUES (%s, %s, 1) "
            "ON CONFLICT (key, window_start) DO UPDATE SET count = usage_counter.count + 1 RETURNING count",
            [key, timezone.now().replace(second=0, microsecond=0)],
        )
        count = cursor.fetchone()[0]
        if random.random() < 0.01:  # old windows are deleted now and then, not on a schedule
            cursor.execute("DELETE FROM usage_counter WHERE window_start < now() - interval '2 days'")
    return count <= settings.RATE_LIMIT_PER_MIN
