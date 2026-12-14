"""A small, safe cache in front of the database (Redis).

Rule number one: the cache is an optimization, never a dependency. If Redis is down, slow
or returns garbage, every call here quietly behaves like a cache miss and the request is
served from the database.
"""

import logging
import os
from functools import lru_cache
from typing import Protocol

import redis

logger = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 60


class Cache(Protocol):
    """What the app needs from a cache. Redis, or a fake dict in tests."""

    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str, ttl_seconds: int) -> None: ...

    def delete(self, key: str) -> None: ...


class RedisCache:
    """Redis behind the Cache contract. Every method swallows Redis errors (fail open)."""

    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    def get(self, key: str) -> str | None:
        try:
            value = self._client.get(key)
        except redis.RedisError as exc:
            # Log the error TYPE only: messages can contain the connection URL (a secret).
            logger.warning("Cache get failed: %s", type(exc).__name__)
            return None
        return value if isinstance(value, str) else None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            # ex= makes Redis delete the key by itself after ttl_seconds.
            self._client.set(key, value, ex=ttl_seconds)
        except redis.RedisError as exc:
            logger.warning("Cache set failed: %s", type(exc).__name__)

    def delete(self, key: str) -> None:
        try:
            self._client.delete(key)
        except redis.RedisError as exc:
            logger.warning("Cache delete failed: %s", type(exc).__name__)


def cache_ttl() -> int:
    """TTL in seconds from CACHE_TTL_SECONDS (1 to 3600), default 60."""
    raw = os.environ.get("CACHE_TTL_SECONDS", str(DEFAULT_TTL_SECONDS))
    try:
        ttl = int(raw)
    except ValueError:
        raise RuntimeError("CACHE_TTL_SECONDS must be a whole number") from None
    if not 1 <= ttl <= 3600:
        raise RuntimeError("CACHE_TTL_SECONDS must be between 1 and 3600")
    return ttl


@lru_cache
def _redis_cache(url: str) -> RedisCache:
    # Short timeouts: a hung Redis must not hang our API. 0.25 s is plenty on a local network.
    client = redis.Redis.from_url(
        url, decode_responses=True, socket_timeout=0.25, socket_connect_timeout=0.25
    )
    return RedisCache(client)


def get_cache() -> Cache | None:
    """The cache to use, or None when REDIS_URL is not set (caching is optional)."""
    url = os.environ.get("REDIS_URL")
    return _redis_cache(url) if url else None
