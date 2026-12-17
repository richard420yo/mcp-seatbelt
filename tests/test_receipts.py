"""ChronologyReceipts checks: hash-chained, payload hashed not stored,
last-verified authority only, tamper loses authority.

Run: python3 -m pytest tests/test_receipts.py
 or: python3 tests/test_receipts.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from mcp_seatbelt import ChronologyReceipts


class TestChronologyReceipts(unittest.TestCase):
    def test_chain_and_states(self):
        r = ChronologyReceipts()
        r.append("transfer", "agent", {"amount": 100}, verified=True, ts=1)
        r.append("transfer", "agent", {"amount": 25000},
                 decision="HELD", reason="over_limit", ts=2)
        self.assertTrue(r.verify())
        states = r.states()
        self.assertEqual(states["start"]["seq"], 0)
        self.assertEqual(states["most_recent"]["decision"], "HELD")
        self.assertEqual(states["most_recent"]["reason"], "over_limit")
        # Held call is referenced, never authority.
        self.assertEqual(states["last_verified"]["seq"], 0)
        self.assertEqual(states["integrity"], "OK")

    def test_payload_hashed_not_stored(self):
        r = ChronologyReceipts()
        receipt = r.append("send_email", "agent",
                           {"to": "someone@example.com", "body": "secret"}, ts=1)
        self.assertNotIn("payload", receipt)
        self.assertNotIn("secret", str(receipt))
        self.assertEqual(receipt["pii_present_flag"], 0)
        self.assertEqual(len(receipt["payload_hash"]), 64)

    def test_linkage_and_head(self):
        r = ChronologyReceipts()
        self.assertEqual(r.head, "GENESIS")
        first = r.append("a", "agent", {"x": 1}, ts=1)
        second = r.append("b", "agent", {"x": 2}, ts=2)
        self.assertEqual(first["prev"], "GENESIS")
        self.assertEqual(second["prev"], first["hash"])
        self.assertEqual(r.head, second["hash"])
        self.assertEqual(len(r), 2)

    def test_deterministic_hash(self):
        a, b = ChronologyReceipts(), ChronologyReceipts()
        ra = a.append("transfer", "agent", {"amount": 100}, verified=True, ts=1)
        rb = b.append("transfer", "agent", {"amount": 100}, verified=True, ts=1)
        self.assertEqual(ra["hash"], rb["hash"])

    def test_tamper_loses_authority_but_stays_referenced(self):
        r = ChronologyReceipts()
        r.append("transfer", "agent", {"amount": 100}, verified=True, ts=1)
        exported = r.export()
        exported[0]["action"] = "delete_everything"  # rewrite history
        loaded = ChronologyReceipts.from_entries(exported)
        self.assertFalse(loaded.verify())
        states = loaded.states()
        self.assertIsNone(states["last_verified"])
        self.assertEqual(states["integrity"], "TAMPERED")
        self.assertEqual(states["most_recent"]["action"], "delete_everything")

    def test_reorder_breaks_chain(self):
        r = ChronologyReceipts()
        r.append("a", "agent", {"x": 1}, ts=1)
        r.append("b", "agent", {"x": 2}, ts=2)
        exported = r.export()
        loaded = ChronologyReceipts.from_entries(exported[::-1])
        self.assertFalse(loaded.verify())

    def test_empty_states(self):
        states = ChronologyReceipts().states()
        self.assertIsNone(states["start"])
        self.assertIsNone(states["most_recent"])
        self.assertIsNone(states["last_verified"])
        self.assertEqual(states["integrity"], "OK")

    def test_held_cannot_be_verified(self):
        r = ChronologyReceipts()
        with self.assertRaises(ValueError):
            r.append("transfer", "agent", {"amount": 1},
                     decision="HELD", verified=True, ts=1)
        self.assertEqual(len(r), 0)  # nothing appended

    def test_invalid_input_appends_nothing(self):
        r = ChronologyReceipts()
        for kwargs in ({"action": "", "actor": "agent"},
                       {"action": "a", "actor": " "},
                       {"action": "a", "actor": "agent", "decision": "MAYBE"}):
            with self.assertRaises(ValueError):
                r.append(payload={"x": 1}, ts=1, **kwargs)
        with self.assertRaises((TypeError, ValueError)):
            r.append("a", "agent", {"amount": float("nan")}, ts=1)
        with self.assertRaises((TypeError, ValueError)):
            r.append("a", "agent", {"fn": object()}, ts=1)
        self.assertEqual(len(r), 0)

    def test_timestamp_regression_rejected(self):
        r = ChronologyReceipts()
        r.append("a", "agent", {"x": 1}, ts=10)
        with self.assertRaises(ValueError):
            r.append("b", "agent", {"x": 2}, ts=9)
        self.assertEqual(len(r), 1)
        self.assertTrue(r.verify())

    def test_returned_receipts_are_copies(self):
        r = ChronologyReceipts()
        receipt = r.append("a", "agent", {"x": 1}, verified=True, ts=1)
        receipt["action"] = "tampered-copy"
        r.entries[0]["action"] = "also-a-copy"
        self.assertTrue(r.verify())
        self.assertEqual(r.states()["last_verified"]["action"], "a")


if __name__ == "__main__":
    unittest.main(verbosity=2)
