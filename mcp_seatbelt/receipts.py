"""Chronology receipts: hash-chained record of AI tool actions.

Every gated action -- allowed or held -- can leave a receipt: what was
attempted, by whom, what the gate decided, and in what order. Receipts
chain by hash, so editing, reordering, or inserting a past entry breaks
verification. The payload itself is never stored, only its SHA-256 hash
(``pii_present_flag`` is 0 by design); whoever holds the original payload
can prove it matches the receipt, and nobody can read it back out.

States follow the chronology model: start point, most recent point,
last verified. Actuation authority is last verified only. If the chain
fails verification, last verified loses authority (returned as None)
while the entries stay referenced and integrity reports TAMPERED --
the system shows something is wrong instead of guessing.

    from mcp_seatbelt import ChronologyReceipts

    receipts = ChronologyReceipts()
    receipts.append("transfer", "agent", {"amount": 100}, verified=True)
    receipts.append("transfer", "agent", {"amount": 25000},
                    decision="HELD", reason="over_limit")
    receipts.verify()   # True
    receipts.states()["last_verified"]["seq"]   # 0; the held call is
                                                # referenced, not authority

Honest limits: in-memory and single-process. A hash chain is
tamper-evident relative to a trusted head hash; without signing keys or
an external anchor (timestamping, WORM storage, publishing the head),
someone who controls the whole log can rewrite it from genesis or
truncate the tail undetectably. Receipts prove record integrity and
order, not that an action was wise or legally admissible.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import threading
import time
from typing import Any, Dict, List, Optional

GENESIS = "GENESIS"
_KIND = "mcp-seatbelt-receipt-v1"
_DECISIONS = ("ALLOW", "HELD")


def _canonical_hash(obj: Any) -> str:
    encoded = json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ChronologyReceipts:
    """Append-only, hash-chained receipts for gated tool actions."""

    def __init__(self, entries: Optional[List[Dict[str, Any]]] = None):
        self._entries: List[Dict[str, Any]] = copy.deepcopy(entries) if entries else []
        self._lock = threading.Lock()

    @classmethod
    def from_entries(cls, entries: List[Dict[str, Any]]) -> "ChronologyReceipts":
        """Load exported receipts for verification. Untrusted input:
        call verify()/states() before trusting any of it."""
        if not isinstance(entries, list) or not all(
            isinstance(e, dict) for e in entries
        ):
            raise ValueError("entries must be a list of receipt dicts")
        return cls(entries)

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def head(self) -> str:
        """Hash of the most recent receipt (GENESIS when empty).
        Anchor this externally to make tail truncation detectable."""
        return self._entries[-1].get("hash", GENESIS) if self._entries else GENESIS

    @property
    def entries(self) -> List[Dict[str, Any]]:
        """Deep copies; mutating them does not mutate the chronology."""
        return copy.deepcopy(self._entries)

    def export(self) -> List[Dict[str, Any]]:
        return self.entries

    def append(
        self,
        action: str,
        actor: str,
        payload: Any,
        decision: str = "ALLOW",
        verified: bool = False,
        reason: Optional[str] = None,
        ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Record one action and return its receipt (a copy).

        Fail closed: invalid input raises and nothing is appended.
        Only an ALLOW can be verified -- a held call is referenced in
        the chronology but never becomes last-verified authority.
        Timestamps must not regress; regressed time is not evidence.
        """
        if not isinstance(action, str) or not action.strip():
            raise ValueError("action must be a non-empty string")
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor must be a non-empty string")
        if decision not in _DECISIONS:
            raise ValueError(f"decision must be one of {_DECISIONS}")
        if verified and decision != "ALLOW":
            raise ValueError("only an ALLOW receipt can be verified")
        if reason is not None and not isinstance(reason, str):
            raise ValueError("reason must be a string or None")
        stamp = time.time() if ts is None else ts
        if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) \
                or not math.isfinite(float(stamp)):
            raise ValueError("ts must be a finite number")
        # Hash before taking the lock / mutating: a payload that cannot
        # be canonically encoded (NaN, non-JSON types) appends nothing.
        payload_hash = _canonical_hash(payload)
        with self._lock:
            if self._entries and float(stamp) < float(self._entries[-1]["ts"]):
                raise ValueError("timestamp regression: chronology holds")
            entry: Dict[str, Any] = {
                "kind": _KIND,
                "seq": len(self._entries),
                "ts": float(stamp),
                "action": action,
                "actor": actor,
                "payload_hash": payload_hash,
                "pii_present_flag": 0,
                "decision": decision,
                "verified": bool(verified),
                "reason": reason,
                "prev": self.head,
            }
            entry["hash"] = _canonical_hash(entry)
            self._entries.append(entry)
            return copy.deepcopy(entry)

    def verify(self) -> bool:
        """Recompute the whole chain: sequence, linkage, and hashes."""
        prev = GENESIS
        for i, entry in enumerate(self._entries):
            if not isinstance(entry, dict):
                return False
            body = {k: v for k, v in entry.items() if k != "hash"}
            try:
                if entry.get("kind") != _KIND or entry.get("seq") != i \
                        or entry.get("prev") != prev \
                        or _canonical_hash(body) != entry.get("hash"):
                    return False
            except (TypeError, ValueError):
                return False
            prev = entry["hash"]
        return True

    def states(self) -> Dict[str, Any]:
        """Start / most recent / last verified, plus integrity.

        Last verified is authority only while the chain verifies; on
        tamper it is withheld (None) and integrity is TAMPERED, while
        start and most recent stay referenced for investigation.
        """
        if not self._entries:
            return {"start": None, "most_recent": None,
                    "last_verified": None, "integrity": "OK"}
        ok = self.verify()
        last_verified = next(
            (e for e in reversed(self._entries)
             if e.get("verified") and e.get("decision") == "ALLOW"),
            None,
        )
        return {
            "start": copy.deepcopy(self._entries[0]),
            "most_recent": copy.deepcopy(self._entries[-1]),
            "last_verified": copy.deepcopy(last_verified) if ok and last_verified else None,
            "integrity": "OK" if ok else "TAMPERED",
        }
