"""Per-window exposure bound: concentration in time.

A per-call bound stops one oversized action. It does not stop a retry
storm: a thousand individually-legal calls concentrated in one window.
WindowBound is the second bound -- per-call is concentration in space,
per-window is concentration in time. (Design feedback from u/QuanTradin,
r/mcp, 2026-12-15: ship both bounds; window first if only one ships.)

Usage as a policy, alone or composed after a per-call check:

    from mcp_seatbelt import data_guard, WindowBound

    window = WindowBound(max_calls=10, max_total=5000, window_seconds=60)

    def policy(name, canonical, flattened):
        if canonical.get("amount", 0) > 10000:      # per-call bound
            return {"status": "HELD", "reason": "over_limit"}
        return window(name, canonical, flattened)    # per-window bound

Semantics, fail closed:
- Only ALLOWed calls consume the window. A HELD call exposed nothing,
  so it is referenced in the decision but never recorded; a retry storm
  cannot keep its own window full by being held.
- Recording happens at policy time, before the tool runs. If the tool
  then raises, the attempt still counted -- exposure was attempted.
- Bounds are per tool name: one tool's storm cannot starve another.
- If max_total is set and no quantity field is found, the call HELDs
  (window_quantity_missing) instead of guessing a quantity.
- A clock that moves backwards HELDs (clock_regression): timestamps
  are evidence, and regressed evidence is NEEDS_MORE_INFORMATION.
- In-memory and single-process. A multi-process deployment needs a
  shared store behind the same check; that is not claimed here.
"""
import math
import threading
import time
from collections import deque
from decimal import Decimal
from typing import Callable, Dict, Optional, Tuple


class WindowBound:
    def __init__(
        self,
        max_calls: Optional[int] = None,
        max_total: Optional[float] = None,
        window_seconds: float = 60.0,
        quantity_keys: Tuple[str, ...] = ("amount", "amount_usd", "quantity", "value", "recipients", "rows"),
        clock: Callable[[], float] = time.monotonic,
    ):
        if max_calls is None and max_total is None:
            raise ValueError("WindowBound needs max_calls and/or max_total")
        if max_calls is not None and (isinstance(max_calls, bool) or not isinstance(max_calls, int) or max_calls <= 0):
            raise ValueError("max_calls must be a positive int")
        if max_total is not None and (isinstance(max_total, bool) or not isinstance(max_total, (int, float, Decimal)) or not math.isfinite(float(max_total)) or float(max_total) <= 0):
            raise ValueError("max_total must be a finite positive number")
        if isinstance(window_seconds, bool) or not isinstance(window_seconds, (int, float)) or not math.isfinite(window_seconds) or window_seconds <= 0:
            raise ValueError("window_seconds must be a finite positive number")
        self.max_calls = max_calls
        self.max_total = float(max_total) if max_total is not None else None
        self.window_seconds = float(window_seconds)
        self.quantity_keys = tuple(k.lower() for k in quantity_keys)
        self._clock = clock
        self._events: Dict[str, deque] = {}  # tool name -> deque[(t, quantity)]
        self._last_seen: Optional[float] = None
        self._lock = threading.Lock()

    def _quantity(self, flattened) -> Optional[float]:
        total = 0.0
        found = False
        for key, value in flattened.items():
            leaf = key.split(".")[-1].split("[")[0].split("{")[0].strip().lower()
            if leaf in self.quantity_keys or leaf.startswith("amount"):
                if isinstance(value, (dict, list, tuple, set)):
                    continue  # container; its flattened leaves are counted
                if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
                    return None
                v = float(value)
                if not math.isfinite(v) or v < 0:
                    return None
                total += v
                found = True
        return total if found else None

    def __call__(self, name, canonical, flattened):
        quantity = self._quantity(flattened)
        if self.max_total is not None and quantity is None:
            return {"status": "HELD", "reason": "window_quantity_missing"}
        with self._lock:
            now = float(self._clock())
            if self._last_seen is not None and now < self._last_seen:
                return {"status": "HELD", "reason": "clock_regression"}
            self._last_seen = now
            events = self._events.setdefault(name, deque())
            cutoff = now - self.window_seconds
            while events and events[0][0] <= cutoff:
                events.popleft()
            if self.max_calls is not None and len(events) >= self.max_calls:
                return {"status": "HELD", "reason": "window_call_limit",
                        "window_calls": len(events), "max_calls": self.max_calls,
                        "window_seconds": self.window_seconds}
            if self.max_total is not None:
                window_total = sum(q for _, q in events)
                if window_total + quantity > self.max_total:
                    return {"status": "HELD", "reason": "window_total_limit",
                            "window_total": window_total, "quantity": quantity,
                            "max_total": self.max_total,
                            "window_seconds": self.window_seconds}
            events.append((now, quantity or 0.0))
            return {"status": "ALLOW"}
