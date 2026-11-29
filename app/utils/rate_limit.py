from time import monotonic


class DiscoveryBudget:
    """Single-worker global budget with bounded concurrent work."""

    def __init__(
        self, capacity: int = 8, per_minute: int = 12, concurrency: int = 4
    ) -> None:
        self.capacity = capacity
        self.refill = per_minute / 60
        self.concurrency = concurrency
        self.tokens: float = capacity
        self.active = 0
        self.updated = monotonic()

    def acquire(self) -> bool:
        now = monotonic()
        self.tokens = min(
            self.capacity, self.tokens + (now - self.updated) * self.refill
        )
        self.updated = now
        if self.active >= self.concurrency or self.tokens < 1:
            return False
        self.tokens -= 1
        self.active += 1
        return True

    def release(self) -> None:
        self.active -= 1
