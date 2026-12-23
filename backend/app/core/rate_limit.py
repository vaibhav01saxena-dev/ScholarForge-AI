from collections import OrderedDict, deque
from functools import lru_cache
from ipaddress import ip_address, ip_network
import math
import secrets
from threading import Lock
import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings


@lru_cache(maxsize=8)
def trusted_networks(value: str):
    try:
        networks = tuple(ip_network(s.strip()) for s in value.split(",") if s.strip())
        if any(net.prefixlen == 0 for net in networks):
            raise ValueError()
        return networks
    except ValueError:
        raise RuntimeError("Configure specific trusted proxy networks or leave the list empty.") from None


def client_identity(request: Request) -> str:
    """Uvicorn must leave the original peer intact. Ignore untrusted forwarding chains."""
    trusted = trusted_networks(settings.trusted_proxy_cidrs)
    try:
        peer = ip_address(request.client.host) if request.client else None
    except ValueError:
        peer = None
    if peer is None:
        return "unknown"
    if not any(peer in net for net in trusted):
        return str(peer)
    chain = ",".join(request.headers.getlist("x-forwarded-for"))
    if len(chain) > 1024 or chain.count(",") >= 16 or "%" in chain:
        return str(peer)
    for part in reversed(chain.split(",")):
        try:
            hop = ip_address(part.strip())
        except ValueError:
            return str(peer)
        if not any(hop in net for net in trusted):
            return str(hop)
    return str(peer)


class Window:
    """Bound accepted events and clients. Refuse overflow without evicting active limits."""

    def __init__(self, per_client: int, total: int, capacity: int, seconds: int = 60):
        self.limit, self.total, self.capacity, self.seconds = per_client, total, capacity, seconds
        self.clients: OrderedDict[str, deque[float]] = OrderedDict()
        self.events: deque[float] = deque()
        self.lock = Lock()

    def clear(self):
        with self.lock:
            self.events.clear()
            self.clients.clear()

    def take(self, client: str) -> int:
        with self.lock:
            now = time.monotonic()
            cutoff = now - self.seconds
            while self.events and self.events[0] <= cutoff:
                self.events.popleft()
            while self.clients and next(iter(self.clients.values()))[-1] <= cutoff:
                self.clients.popitem(last=False)
            bucket = self.clients.get(client)
            if bucket is not None:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
            if len(self.events) >= self.total:
                wait_for = self.events[0]
            elif bucket is None and len(self.clients) >= self.capacity:
                wait_for = next(iter(self.clients.values()))[-1]
            elif bucket and len(bucket) >= self.limit:
                wait_for = bucket[0]
            else:
                if bucket is None:
                    bucket = self.clients[client] = deque()
                self.clients.move_to_end(client)
                bucket.append(now)
                self.events.append(now)
                return 0
            return max(1, math.ceil(wait_for - cutoff))


demo_attempts = Window(10, 300, 256)
guest_session_daily = Window(10, 300, 512, seconds=86400)


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, max_requests: int = 120, window_seconds: int = 60):
        super().__init__(app)
        self._hits = Window(max_requests, 3600, 1024, window_seconds)

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path == "/health" or path.startswith("/_next/") or path == "/icon.svg":
            return await call_next(request)
        started = time.monotonic()
        client = client_identity(request)
        wait = self._hits.take(client)
        if not wait and request.url.path.rstrip("/") == "/api/v1/auth/demo-session":
            wait = demo_attempts.take(client)
        if wait:
            response = JSONResponse({"detail": "Too many requests. Try again later."},
                                    status_code=429, headers={"Retry-After": str(wait)})
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Request-ID"] = secrets.token_hex(12)
        response.headers["Server-Timing"] = f"app;dur={(time.monotonic() - started) * 1000:.1f}"
        return response
