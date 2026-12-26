"""Slows a caller that keeps sending wrong keys.

Only replies to wrong keys change: a key is always looked at first, so a valid one is never held
back, even from an address others share, such as a proxy. Each process counts for itself.
"""

import asyncio
import ipaddress
import time
from collections import OrderedDict
from collections.abc import Callable

FREE = 30
"""Wrong keys one address may send in a window before it is slowed."""
WINDOW_S = 60
DELAY_S = 1.0
MOST_ADDRESSES = 10_000
MOST_WAITING = 100
"""Replies held back at once. Past this they are refused at once, so waiting cannot pile up."""


def _who(address: str) -> str:
    """One IPv6 caller usually holds a whole /64, so that is counted as one."""
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(found, ipaddress.IPv6Address):
        if found.ipv4_mapped is not None:
            return str(found.ipv4_mapped)
        return str(ipaddress.ip_network((int(found) >> 64 << 64, 64)))
    return str(found)


class WrongKeys:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._seen: OrderedDict[str, tuple[float, int]] = OrderedDict()
        self._waiting = 0

    def __len__(self) -> int:
        return len(self._seen)

    def wrong(self, address: str) -> int | None:
        """Count one wrong key. The seconds to wait if this address has sent too many."""
        # A forwarded header can be very long, and this is kept in memory.
        who, now = _who(address[:64]), self._clock()
        since, count = self._seen.pop(who, (now, 0))
        if now - since >= WINDOW_S:
            since, count = now, 0
        self._seen[who] = (since, count + 1)
        if len(self._seen) > MOST_ADDRESSES:
            self._seen.popitem(last=False)
        return None if count < FREE else max(1, round(since + WINDOW_S - now))

    async def hold_back(self) -> None:
        if self._waiting >= MOST_WAITING:
            return
        self._waiting += 1
        try:
            await asyncio.sleep(DELAY_S)
        finally:
            self._waiting -= 1
