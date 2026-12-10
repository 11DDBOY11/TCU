import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Header, Request

from .config import get_settings
from .errors import AuthorizationFailure, RateLimitExceeded

ALLOWED_ROLES = frozenset({"central_coordinator", "pharmacist", "procurement_manager", "doctor", "viewer"})
ALLOWED_FACILITIES = frozenset({"NETWORK", "FAC-A", "FAC-B", "FAC-C"})


@dataclass(frozen=True)
class Actor:
    """Authenticated demo actor context."""

    role: str
    facility: str
    auth_mode: str


def create_demo_token(role: str, facility: str) -> tuple[str, int]:
    """Issue a short-lived HMAC-SHA256 JWT for simulated MVP stakeholder roles."""
    if role not in ALLOWED_ROLES:
        raise AuthorizationFailure(f"Invalid demo role '{role}'.")
    if facility not in ALLOWED_FACILITIES:
        raise AuthorizationFailure(f"Invalid demo facility '{facility}'.")

    settings = get_settings()
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "sub": f"{role}:{facility}",
        "role": role,
        "facility": facility,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "iss": "tcu-pharmacy-mvp",
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, settings.jwt_expire_minutes * 60


def decode_demo_token(token: str) -> Actor:
    """Verify and decode a signed demo JWT token."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer="tcu-pharmacy-mvp",
        )
    except jwt.PyJWTError as exc:
        raise AuthorizationFailure("Invalid or expired authentication token.") from exc

    role = str(payload.get("role", ""))
    facility = str(payload.get("facility", ""))
    if role not in ALLOWED_ROLES or facility not in ALLOWED_FACILITIES:
        raise AuthorizationFailure("Token claims contain unauthorized role or facility.")
    return Actor(role=role, facility=facility, auth_mode="jwt")


def get_actor(
    authorization: str | None = Header(default=None),
    x_demo_role: str = Header(default="central_coordinator"),
    x_demo_facility: str = Header(default="NETWORK"),
) -> Actor:
    """Resolve actor from signed Bearer JWT or (when enabled) demo headers."""
    settings = get_settings()
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        return decode_demo_token(token)

    if not settings.allow_demo_headers:
        raise AuthorizationFailure("Authentication token required.")

    if x_demo_role not in ALLOWED_ROLES:
        raise AuthorizationFailure(f"Invalid demo role '{x_demo_role}'.")
    if x_demo_facility not in ALLOWED_FACILITIES:
        raise AuthorizationFailure(f"Invalid demo facility '{x_demo_facility}'.")
    return Actor(role=x_demo_role, facility=x_demo_facility, auth_mode="demo_header")


def require_roles(actor: Actor, allowed: set[str], message: str) -> None:
    """Deny-by-default role check."""
    if actor.role not in allowed:
        raise AuthorizationFailure(message)


class InMemoryRateLimiter:
    """Sliding-window in-memory rate limiter for write/import/simulation routes."""

    def __init__(self, max_requests_per_minute: int = 120) -> None:
        self.max_requests = max_requests_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        """Record a hit and raise RateLimitExceeded if window limit is exceeded."""
        now = time.monotonic()
        cutoff = now - 60.0
        bucket = self._hits[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            raise RateLimitExceeded("Rate limit exceeded. Please wait before retrying.")
        bucket.append(now)

    def reset(self) -> None:
        """Clear rate-limit buckets (used in tests)."""
        self._hits.clear()


rate_limiter = InMemoryRateLimiter(max_requests_per_minute=get_settings().rate_limit_per_minute)


def enforce_rate_limit(request: Request) -> None:
    """FastAPI dependency enforcing per-client rate limiting on sensitive endpoints."""
    client_ip = request.client.host if request.client else "unknown"
    rate_limiter.check(client_ip)
