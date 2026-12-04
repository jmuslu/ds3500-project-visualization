"""Cache for visualization results."""
import json
import logging

import fakeredis

logger = logging.getLogger(__name__)


class VisualCache:
    def __init__(self, ttl_seconds=300):
        self.client = fakeredis.FakeRedis(decode_responses=True)
        self.ttl_seconds = ttl_seconds

    def make_key(self, tables, params):
        """Build a key from every table involved and every request parameter.

        Example: visual:|spending|:agg=avg&chart_type=aggregate&group_by=state&...
        Each table name sits between | marks so invalidate_table() can find
        every key that uses that table, including comparisons.
        """
        table_part = "|" + "|".join(sorted(tables)) + "|"
        param_part = "&".join(f"{name}={params[name]}" for name in sorted(params))
        return f"visual:{table_part}:{param_part}"

    def get(self, tables, params):
        """Return the cached response dictionary, or None."""
        key = self.make_key(tables, params)
        cached = self.client.get(key)
        if cached is None:
            logger.debug("Visual cache MISS: %s", key)
            return None
        logger.debug("Visual cache HIT: %s", key)
        return json.loads(cached)

    def set(self, tables, params, response):
        """Cache a response dictionary until the TTL expires."""
        key = self.make_key(tables, params)
        self.client.set(key, json.dumps(response), ex=self.ttl_seconds)

    def invalidate_table(self, table):
        """Remove every cached result that uses this table.

        Call this right after a table's data is successfully changed.
        """
        keys = list(self.client.scan_iter(match=f"visual:*|{table}|*"))
        if keys:
            self.client.delete(*keys)
        logger.debug("Invalidated visual cache for %s: %d keys", table, len(keys))

    def invalidate_all(self):
        """Remove every cached visualization result."""
        self.client.flushdb()
        logger.debug("Invalidated all visual cache entries")


visual_cache = VisualCache()
