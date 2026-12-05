"""
ratelimit.py: a tiny per-visitor limiter (no extra library).

Why: live lookups spend our free CoinGecko quota. Our own global limit (coingecko.py) protects the quota, but one
busy visitor could use it all up. This limits each visitor separately, so a public demo stays usable for everyone.
"""
import threading
import time
from collections import defaultdict, deque


class Limiter:
    def __init__(self, max_calls, per_seconds=60):
        self.max, self.per = max(1, int(max_calls)), per_seconds
        self.hits = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key, now=None):
        """Return None if the call is allowed (and count it), or the number of seconds to wait."""
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self.hits[key]
            while q and now - q[0] >= self.per:
                q.popleft()
            if len(q) >= self.max:
                return int(self.per - (now - q[0])) + 1
            q.append(now)
            if len(self.hits) > 5000:                      # forget visitors who went quiet
                for k in [k for k, v in self.hits.items() if not v or now - v[-1] >= self.per]:
                    del self.hits[k]
            return None


def client_ip(forwarded_for, peer):
    """Visitor address. Behind a host's proxy (Render, etc.) the LAST X-Forwarded-For entry is the one the proxy
    added itself; earlier entries can be faked by the visitor, so they are ignored."""
    if forwarded_for:
        parts = [p.strip() for p in forwarded_for.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return peer or "unknown"
