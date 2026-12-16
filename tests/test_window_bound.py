"""WindowBound checks: concentration in time, fail closed.

Run: python3 -m pytest tests/test_window_bound.py
 or: python3 tests/test_window_bound.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from mcp_seatbelt import WindowBound, data_guard


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def call(bound, amount=100, name="transfer"):
    return bound(name, {"amount": amount}, {"amount": amount})


class TestWindowBound(unittest.TestCase):
    def test_retry_storm_held_at_call_limit(self):
        b = WindowBound(max_calls=10, window_seconds=60, clock=FakeClock())
        for _ in range(10):
            self.assertEqual(call(b)["status"], "ALLOW")
        held = call(b)
        self.assertEqual(held["status"], "HELD")
        self.assertEqual(held["reason"], "window_call_limit")

    def test_window_slides_and_allows_again(self):
        clock = FakeClock()
        b = WindowBound(max_calls=2, window_seconds=60, clock=clock)
        call(b); call(b)
        self.assertEqual(call(b)["status"], "HELD")
        clock.t += 61
        self.assertEqual(call(b)["status"], "ALLOW")

    def test_held_calls_do_not_consume_window(self):
        clock = FakeClock()
        b = WindowBound(max_calls=1, window_seconds=60, clock=clock)
        self.assertEqual(call(b)["status"], "ALLOW")
        for _ in range(50):  # storm of held retries
            self.assertEqual(call(b)["status"], "HELD")
        clock.t += 61  # original event expires; held retries never recorded
        self.assertEqual(call(b)["status"], "ALLOW")

    def test_total_exposure_bound(self):
        b = WindowBound(max_total=5000, window_seconds=60, clock=FakeClock())
        for _ in range(5):
            self.assertEqual(call(b, 1000)["status"], "ALLOW")
        held = call(b, 1)  # individually tiny, concentrated total is over
        self.assertEqual(held["status"], "HELD")
        self.assertEqual(held["reason"], "window_total_limit")

    def test_both_bounds_together(self):
        b = WindowBound(max_calls=100, max_total=250, window_seconds=60, clock=FakeClock())
        self.assertEqual(call(b, 100)["status"], "ALLOW")
        self.assertEqual(call(b, 100)["status"], "ALLOW")
        self.assertEqual(call(b, 100)["reason"], "window_total_limit")

    def test_missing_quantity_fails_closed(self):
        b = WindowBound(max_total=5000, clock=FakeClock())
        held = b("send_email", {"to": "x"}, {"to": "x"})
        self.assertEqual(held["status"], "HELD")
        self.assertEqual(held["reason"], "window_quantity_missing")

    def test_per_tool_isolation(self):
        b = WindowBound(max_calls=1, window_seconds=60, clock=FakeClock())
        self.assertEqual(call(b, name="transfer")["status"], "ALLOW")
        self.assertEqual(call(b, name="transfer")["status"], "HELD")
        self.assertEqual(call(b, name="send_email")["status"], "ALLOW")

    def test_clock_regression_held(self):
        clock = FakeClock()
        b = WindowBound(max_calls=10, clock=clock)
        self.assertEqual(call(b)["status"], "ALLOW")
        clock.t -= 5
        held = call(b)
        self.assertEqual(held["status"], "HELD")
        self.assertEqual(held["reason"], "clock_regression")

    def test_invalid_config_rejected(self):
        for kwargs in ({}, {"max_calls": 0}, {"max_calls": True},
                       {"max_total": -1}, {"max_total": float("nan")},
                       {"max_calls": 1, "window_seconds": 0}):
            with self.assertRaises(ValueError):
                WindowBound(**kwargs)

    def test_composed_with_per_call_bound_via_data_guard(self):
        window = WindowBound(max_calls=3, max_total=1000, window_seconds=60, clock=FakeClock())

        def policy(name, canonical, flattened):
            if canonical.get("amount", 0) > 10000:
                return {"status": "HELD", "reason": "over_limit"}
            return window(name, canonical, flattened)

        @data_guard(policy, on_block="hold")
        def transfer(amount):
            return f"sent {amount}"

        self.assertEqual(transfer(100), "sent 100")
        self.assertEqual(transfer(25000)["reason"], "over_limit")  # per-call; window untouched
        self.assertEqual(transfer(100), "sent 100")
        self.assertEqual(transfer(100), "sent 100")
        self.assertEqual(transfer(100)["reason"], "window_call_limit")  # retry storm held


if __name__ == "__main__":
    unittest.main(verbosity=2)
