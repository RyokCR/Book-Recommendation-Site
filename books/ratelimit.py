"""Per-IP rate limit on recommendation requests (NFR-4; system-design §2.2, §3)."""

import hashlib
import logging
import random

from django.conf import settings
from django.db import connection
from django.utils import timezone

logger = logging.getLogger(__name__)


def client_ip(request):
    """The visitor's IP as set by the Cloudflare edge in front of Render (system-design §3).

    Not X-Forwarded-For: Render appends to it, so its first entry is whatever the client sent.
    The measure-latency workflow checks that a forged True-Client-IP doesn't dodge the limit.
    """
    ip = request.META.get("HTTP_TRUE_CLIENT_IP") or request.META.get("HTTP_CF_CONNECTING_IP")
    if not ip and not settings.DEBUG:
        # Every visitor would share Render's proxy address, so the limit would be site-wide.
        logger.warning("No Cloudflare client IP header; rate limiting on REMOTE_ADDR")
    return ip or request.META.get("REMOTE_ADDR", "")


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
