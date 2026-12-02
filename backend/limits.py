"""Bounded, single-process fixed-window request limiter."""
from collections import OrderedDict
from threading import Lock
from time import monotonic

class RateLimiter:
    def __init__(self, capacity=10000, window=60):
        self.entries = OrderedDict()
        self.lock = Lock()
        self.capacity = capacity
        self.window = window

    def allow(self, key, limit):
        now = monotonic()
        with self.lock:
            while self.entries and next(iter(self.entries.values()))[0] <= now:
                self.entries.popitem(last=False)
            if key not in self.entries:
                if len(self.entries) >= self.capacity:
                    return False
                self.entries[key] = (now + self.window, 0)
            expiry, count = self.entries[key]
            if count >= limit:
                return False
            self.entries[key] = (expiry, count + 1)
            return True
