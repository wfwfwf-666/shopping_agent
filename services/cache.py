"""缓存：现在用 Redis，换实现只需改这个文件。"""

import json
import os

import redis.asyncio as redis

r = redis.from_url(os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"))


async def cache_get(key: str):
    """读取缓存"""
    try:
        raw = await r.get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


async def cache_set(key: str, value, ttl: int = 600):
    """写入缓存"""
    try:
        await r.setex(key, ttl, json.dumps(value, ensure_ascii=False))
    except Exception as e:
        print(f"[cache] 写入失败: {type(e).__name__}")

