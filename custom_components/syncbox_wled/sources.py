"""Which sync box to follow when several broadcast on the same network (no HA imports)."""
from __future__ import annotations

TAKEOVER_AFTER = 60.0  # s the followed box must be silent before another one may take over
MAX_SOURCES = 16
MOVED_AFTER = 60.0  # s of silence before a pinned box may have moved
SETTLED_AFTER = 20.0  # s another sender must have been heard to be suggested


class SourceFilter:
    """Accept frames from one box only.

    With ``box_ip`` set, only that sender is followed. Otherwise the first box heard is
    followed until it has been silent for ``TAKEOVER_AFTER``, which is long enough to ride
    out the box's own short Wi-Fi reconnects.
    """

    def __init__(self, box_ip: str | None = None) -> None:
        self.box_ip = box_ip or None
        self.current: str | None = self.box_ip
        self._last: dict[str, float] = {}
        self._first: dict[str, float] = {}  # start of each sender's current run
        self._count: dict[str, int] = {}
        self.rates: dict[str, float] = {}

    def accept(self, ip: str, now: float) -> bool:
        """Record a valid frame from ``ip``; True if it's from the box being followed."""
        if ip not in self._last and len(self._last) >= MAX_SOURCES:
            self._forget(min(self._last, key=self._last.__getitem__))
        if self.box_ip is None and ip != self.current:
            heard = self._last.get(self.current) if self.current else None
            if heard is None or now - heard > TAKEOVER_AFTER:
                self.current = ip
        if now - self._last.get(ip, float("-inf")) > MOVED_AFTER:
            self._first[ip] = now
        self._last[ip] = now
        self._count[ip] = self._count.get(ip, 0) + 1
        return ip == self.current

    def _forget(self, ip: str) -> None:
        for d in (self._last, self._first, self._count, self.rates):
            d.pop(ip, None)

    def silent(self, now: float, since: float) -> bool:
        """True once the pinned box has not been heard for a while (``since``: when listening began)."""
        return self.box_ip is not None and now - self._last.get(self.box_ip, since) > MOVED_AFTER

    def newcomers(self, now: float) -> set[str]:
        """Senders heard steadily that only turned up after the pinned box was last heard."""
        gone = self._last.get(self.box_ip, float("-inf"))
        return {ip for ip, t in self._last.items()
                if now - t < 5 and now - self._first[ip] >= SETTLED_AFTER and self._first[ip] > gone}

    def update_rates(self, period: float) -> None:
        self.rates = {ip: self._count.get(ip, 0) / period for ip in self._last}
        self._count.clear()

    def describe(self, now: float) -> list[dict]:
        return [{"ip": ip, "followed": ip == self.current, "rate_per_s": self.rates.get(ip, 0.0),
                 "seconds_since_frame": round(now - t, 1)} for ip, t in sorted(self._last.items())]
