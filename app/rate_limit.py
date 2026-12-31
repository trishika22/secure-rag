""" Rate limit logic for the Secure RAG application.

Input: user ID (who is asking).
Output: whether the request is allowed, and if not,
        how many seconds to wait before retrying.
Rule: at most 5 requests per 60 seconds per user (configurable).
"""

from collections import defaultdict, deque
from typing import Callable
import threading
import time
import math

class RateLimiter:
    def __init__(self, limit: int = 5, window_seconds: int = 60, clock: Callable[[], float] = time.monotonic):
        if limit < 1:
            raise ValueError("limit must be atleast 1")
        
        self.limit = limit
        self.window_seconds = window_seconds
        self.clock = clock
        self.request_times_per_user = defaultdict(deque)
        self._lock = threading.Lock()

    def is_allowed(self, user_id: str) -> tuple[bool, int]:
        with self._lock:
            current_time = self.clock()

            q = self.request_times_per_user[user_id]
            while q and q[0] <= (current_time - self.window_seconds):
                q.popleft()

            if len(q) >= self.limit:
                wait = math.ceil((q[0] + self.window_seconds) - current_time)
                return (False, wait)
            
            q.append(current_time)
            return (True, 0)