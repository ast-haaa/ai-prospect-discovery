from collections import OrderedDict
from time import monotonic


class DiscoveryBudget:
    """Global and per-client budget with bounded concurrent work and quota isolation."""

    def __init__(
        self,
        capacity: int = 8,
        per_minute: int = 12,
        concurrency: int = 4,
        client_capacity: int = 4,
        client_per_minute: int = 6,
    ) -> None:
        self.capacity = capacity
        self.refill = per_minute / 60
        self.concurrency = concurrency
        self.tokens: float = capacity
        self.active = 0
        self.updated = monotonic()

        self.client_capacity = client_capacity
        self.client_refill = client_per_minute / 60
        self.client_tokens: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def _client_acquire(self, client_id: str, now: float) -> bool:
        if client_id in self.client_tokens:
            last_updated, tokens = self.client_tokens[client_id]
            tokens = min(
                float(self.client_capacity),
                tokens + (now - last_updated) * self.client_refill,
            )
        else:
            tokens = float(self.client_capacity)

        allowed = tokens >= 1.0
        if allowed:
            tokens -= 1.0

        self.client_tokens[client_id] = (now, tokens)
        self.client_tokens.move_to_end(client_id)
        while len(self.client_tokens) > 512:
            self.client_tokens.popitem(last=False)
        return allowed

    def acquire(self, client_id: str | None = None) -> bool:
        now = monotonic()
        self.tokens = min(
            float(self.capacity), self.tokens + (now - self.updated) * self.refill
        )
        self.updated = now

        if self.active >= self.concurrency or self.tokens < 1.0:
            return False

        if client_id is not None and not self._client_acquire(client_id, now):
            return False

        self.tokens -= 1.0
        self.active += 1
        return True

    def release(self) -> None:
        self.active -= 1
