import os
import json
import logging
from typing import Optional, Any

logger = logging.getLogger("services.cache")

redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")

_redis_client = None
_redis_enabled = False


def _get_redis():
    global _redis_client, _redis_enabled
    if _redis_client is None:
        try:
            import redis
            _redis_client = redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=2)
            _redis_client.ping()
            _redis_enabled = True
            logger.info("Redis cache connected")
        except Exception as e:
            logger.warning(f"Redis unavailable: {e}")
            _redis_enabled = False
    return _redis_client


class CacheWrapper:
    @property
    def enabled(self) -> bool:
        _get_redis()
        return _redis_enabled

    def get(self, key: str) -> Optional[str]:
        r = _get_redis()
        if r is None:
            return None
        try:
            return r.get(key)
        except Exception:
            return None

    def set(self, key: str, value: Any, ttl: int = 3600) -> bool:
        r = _get_redis()
        if r is None:
            return False
        try:
            if isinstance(value, (dict, list)):
                value = json.dumps(value)
            r.setex(key, ttl, value)
            return True
        except Exception as e:
            logger.warning(f"Cache set failed: {e}")
            return False

    def delete(self, key: str) -> bool:
        r = _get_redis()
        if r is None:
            return False
        try:
            r.delete(key)
            return True
        except Exception:
            return False


cache = CacheWrapper()
