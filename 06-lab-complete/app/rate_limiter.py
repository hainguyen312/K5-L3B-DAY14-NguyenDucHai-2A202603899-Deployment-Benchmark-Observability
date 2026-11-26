"""
Rate limiting (tiêu chí 7).

  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây (sliding window)
  • Vượt giới hạn → HTTP 429 kèm header Retry-After
  • State lưu trong Redis (sorted set) để mọi worker / instance dùng chung và vẫn còn
    sau khi restart agent
"""
import hashlib
import math
import time
import uuid

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60

# Chạy nguyên tử trong Redis: dọn request cũ → đếm → thêm nếu còn chỗ.
# Trả về {được phép (1/0), số giây cần chờ}.
_SLIDING_WINDOW_LUA = """
local key    = KEYS[1]
local now    = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit  = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count < limit then
  redis.call('ZADD', key, now, member)
  redis.call('EXPIRE', key, math.ceil(window))
  return {1, 0}
end
local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
local retry = window - (now - tonumber(oldest[2]))
return {0, tostring(retry)}
"""
_script = r.register_script(_SLIDING_WINDOW_LUA)


def _redis_key(api_key: str) -> str:
    # Không lưu API key thô trong Redis
    digest = hashlib.sha256(api_key.encode()).hexdigest()[:16]
    return f"ratelimit:{digest}"


def check_rate_limit(key: str) -> None:
    limit = settings.rate_limit_per_minute
    allowed, retry = _script(
        keys=[_redis_key(key)],
        args=[time.time(), WINDOW_SECONDS, limit, uuid.uuid4().hex],
    )
    if int(allowed) != 1:
        retry_after = max(1, math.ceil(float(retry)))
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded: {limit} requests / {WINDOW_SECONDS}s",
            headers={"Retry-After": str(retry_after)},
        )
