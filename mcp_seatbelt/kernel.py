import asyncio
from decimal import Decimal
import functools
import hashlib
import inspect
import json
import math
from typing import Any, Callable, Dict, List, Optional, Tuple
# 1. SDK Guard Decorator (Sync + Async, Nested Flattening, Hold or Raise)
def _flatten_arguments(
    obj: Any,
    prefix: str = "",
    out: Optional[Dict[str, Any]] = None,
    seen: Optional[set] = None,
) -> Dict[str, Any]:
    if out is None:
        out = {}
    if seen is None:
        seen = set()
    if isinstance(obj, (dict, list, tuple, set)):
        obj_id = id(obj)
        if obj_id in seen:
            raise ValueError(f"Cyclic structure detected at {prefix or 'root'}")
        seen.add(obj_id)
    try:
        if isinstance(obj, dict):
            for k, v in obj.items():
                key_str = str(k)
                path = f"{prefix}.{key_str}" if prefix else key_str
                out[path] = v
                _flatten_arguments(v, path, out, seen)
        elif isinstance(obj, (list, tuple)):
            for idx, item in enumerate(obj):
                path = f"{prefix}[{idx}]"
                out[path] = item
                _flatten_arguments(item, path, out, seen)
        elif isinstance(obj, set):
            for idx, item in enumerate(obj):
                path = f"{prefix}{{{idx}}}"
                out[path] = item
                _flatten_arguments(item, path, out, seen)
    finally:
        if isinstance(obj, (dict, list, tuple, set)):
            seen.remove(id(obj))
    return out
def data_guard(policy_fn: Callable, on_block: str = "raise", allow_varargs: bool = False):
    if on_block not in ("raise", "hold"):
        raise ValueError("on_block must be 'raise' or 'hold'")
    def decorator(func: Callable):
        sig = inspect.signature(func)
        is_coro = inspect.iscoroutinefunction(func)
        var_positional_names = {
            name for name, param in sig.parameters.items()
            if param.kind is inspect.Parameter.VAR_POSITIONAL
        }
        def _evaluate(args, kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            canonical_args = dict(bound.arguments)
            # Bare *args values have no semantic parameter name, so an
            # amount-style policy cannot reliably identify what they mean.
            # Fail closed unless the caller explicitly opts in and the
            # policy is written to inspect flattened paths such as args[0].
            if not allow_varargs:
                for name in var_positional_names:
                    if canonical_args.get(name):
                        return {
                            "status": "HELD",
                            "reason": "unnamed_varargs_not_allowed",
                        }
            # v3.2 draft fix (fuzz finding 2026-12-15): recursive
            # validation runs by default before policy, fail closed.
            # A simple amount-limit policy alone previously let string,
            # negative, NaN and boolean amounts through.
            try:
                validate_payload(canonical_args)
            except ValueError as e:
                return {"status": "HELD", "reason": f"validation_failed: {e}"}
            flattened_args = _flatten_arguments(canonical_args)
            return policy_fn(func.__name__, canonical_args, flattened_args)
        if is_coro:
            @functools.wraps(func)
            async def async_wrapper(*args, **kwargs):
                decision = _evaluate(args, kwargs)
                if decision.get("status") != "ALLOW":
                    if on_block == "hold":
                        return {
                            "status": "HELD",
                            "function": func.__name__,
                            "reason": decision.get("reason", "policy_blocked"),
                            "decision": decision,
                        }
                    raise PermissionError(f"DATA-Guard blocked {func.__name__}: {decision.get('reason')}")
                return await func(*args, **kwargs)
            return async_wrapper
        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            decision = _evaluate(args, kwargs)
            if decision.get("status") != "ALLOW":
                if on_block == "hold":
                    return {
                        "status": "HELD",
                        "function": func.__name__,
                        "reason": decision.get("reason", "policy_blocked"),
                        "decision": decision,
                    }
                raise PermissionError(f"DATA-Guard blocked {func.__name__}: {decision.get('reason')}")
            return func(*args, **kwargs)
        return sync_wrapper
    return decorator
# 2. Front-Door Schema + Cycle-Safe Recursive Validator
def _is_valid_finite_number(val: Any) -> bool:
    if isinstance(val, bool):
        return False
    if isinstance(val, (int, float)):
        return math.isfinite(val)
    if isinstance(val, Decimal):
        return val.is_finite()
    return False
def validate_event_schema(
    event: Dict[str, Any],
    required_fields: Dict[str, Tuple[type, ...]],
    non_negative_aliases: Tuple[str, ...] = ("amount", "amount_usd", "limit", "quantity", "value"),
) -> None:
    if not isinstance(event, dict):
        raise ValueError("Event payload must be a dict")
    for field, allowed_types in required_fields.items():
        if field not in event or event[field] is None:
            raise ValueError(f"Missing required schema field: {field}")
        val = event[field]
        if isinstance(val, bool) and bool not in allowed_types:
            raise ValueError(f"Boolean not allowed on '{field}'")
        if not isinstance(val, allowed_types):
            raise ValueError(f"Schema type mismatch on '{field}': got {type(val).__name__}")
    validate_payload(event, non_negative_aliases=non_negative_aliases)
def validate_payload(
    obj: Any,
    path: str = "root",
    non_negative_aliases: Tuple[str, ...] = ("amount", "amount_usd", "limit", "quantity"),
    _seen: Optional[set] = None,
) -> None:
    if _seen is None:
        _seen = set()
    if isinstance(obj, (dict, list, tuple, set)):
        obj_id = id(obj)
        if obj_id in _seen:
            raise ValueError(f"Cyclic reference detected at {path}")
        _seen.add(obj_id)
    try:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if not isinstance(k, str):
                    raise ValueError(f"Non-string dict key at {path}: {type(k).__name__}")
                child_path = f"{path}.{k}"
                norm_k = k.strip().lower()
                if norm_k in non_negative_aliases or norm_k.startswith("amount"):
                    if not _is_valid_finite_number(v):
                        raise ValueError(f"Invalid numeric type or non-finite value at {child_path}: {v!r}")
                    if v < 0:
                        raise ValueError(f"Negative value disallowed at {child_path}: {v}")
                validate_payload(v, child_path, non_negative_aliases, _seen)
        elif isinstance(obj, (list, tuple)):
            for idx, item in enumerate(obj):
                validate_payload(item, f"{path}[{idx}]", non_negative_aliases, _seen)
        elif isinstance(obj, set):
            for idx, item in enumerate(obj):
                validate_payload(item, f"{path}{{{idx}}}", non_negative_aliases, _seen)
        elif isinstance(obj, float):
            if not math.isfinite(obj):
                raise ValueError(f"Non-finite float detected at {path}")
        elif isinstance(obj, Decimal):
            if not obj.is_finite():
                raise ValueError(f"Non-finite Decimal detected at {path}")
    finally:
        if isinstance(obj, (dict, list, tuple, set)):
            _seen.remove(id(obj))
# 3. Full-Record Witness Chain Verifier + External Anchor Check
SCHEMA_VERSION = "dg-witness-v3.1"
def compute_leaf_hash(record: Dict[str, Any]) -> str:
    body_to_hash = {k: v for k, v in record.items() if k != "leaf_hash"}
    body_to_hash.setdefault("schema_version", SCHEMA_VERSION)
    encoded = json.dumps(body_to_hash, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(b"\x00" + encoded).hexdigest()
def verify_chain(
    records: List[Dict[str, Any]],
    expected_count: Optional[int] = None,
    expected_tip_hash: Optional[str] = None,
) -> Tuple[bool, str]:
    if expected_count is not None and len(records) != expected_count:
        return False, f"tail_truncation_or_count_mismatch(got={len(records)}, expected={expected_count})"
    expected_prev = "0" * 64
    for idx, record in enumerate(records):
        if record.get("index") != idx:
            return False, f"non_monotonic_index_at_{idx}"
        if record.get("prev_hash") != expected_prev:
            return False, f"broken_prev_hash_at_{idx}"
        recomputed = compute_leaf_hash(record)
        if record.get("leaf_hash") != recomputed:
            return False, f"leaf_tampering_detected_at_{idx}"
        expected_prev = recomputed
    if expected_tip_hash is not None and expected_prev != expected_tip_hash:
        return False, "tip_hash_anchor_mismatch"
    return True, "ok"
# 4. Paired Multi-Station Buoy Corroboration (Spatial Delta per Timestamp)
def corroborate_buoys(
    records: List[Dict[str, Any]],
    metric_key: str,
    max_spatial_delta: float,
    min_stations: int = 2,
    min_paired_timestamps: int = 5,
    min_coverage_rate: float = 0.80,
    window_timestamps: int = 25,
) -> Dict[str, Any]:
    by_ts: Dict[str, Dict[str, float]] = {}
    for r in records:
        ts = r.get("timestamp")
        station = r.get("station_id")
        val = r.get(metric_key)
        if not ts or not station:
            continue
        if _is_valid_finite_number(val):
            by_ts.setdefault(ts, {})[station] = float(val)
    if not by_ts:
        return {"verified": False, "reason": "no_valid_observations"}
    latest_timestamps = sorted(by_ts.keys(), reverse=True)[:window_timestamps]
    paired_deltas: List[float] = []
    for ts in latest_timestamps:
        station_readings = by_ts[ts]
        if len(station_readings) >= min_stations:
            vals = list(station_readings.values())
            paired_deltas.append(max(vals) - min(vals))
    coverage_rate = len(paired_deltas) / len(latest_timestamps)
    if len(paired_deltas) < min_paired_timestamps or coverage_rate < min_coverage_rate:
        return {
            "verified": False,
            "reason": "insufficient_multi_station_coverage",
            "paired_timestamps": len(paired_deltas),
            "window_size": len(latest_timestamps),
            "coverage_rate": round(coverage_rate, 3),
        }
    worst_spatial_delta = max(paired_deltas)
    mean_spatial_delta = sum(paired_deltas) / len(paired_deltas)
    if worst_spatial_delta > max_spatial_delta:
        return {
            "verified": False,
            "reason": "spatial_station_divergence",
            "worst_spatial_delta": round(worst_spatial_delta, 4),
            "max_spatial_delta": max_spatial_delta,
        }
    return {
        "verified": True,
        "paired_timestamps": len(paired_deltas),
        "coverage_rate": round(coverage_rate, 3),
        "mean_spatial_delta": round(mean_spatial_delta, 4),
        "worst_spatial_delta": round(worst_spatial_delta, 4),
        "latest_timestamp": latest_timestamps[0],
    }
# 5. RFC-6962 Domain-Separated Incremental Merkle Log + Checkpoint Recovery
class IncrementalMerkleLog:
    LEAF_PREFIX = b"\x00"
    NODE_PREFIX = b"\x01"
    def __init__(self):
        self.frontier: List[bytes] = []
        self.count: int = 0
    @staticmethod
    def _validate_digest_hex(leaf_hash_hex: str) -> bytes:
        if not isinstance(leaf_hash_hex, str) or len(leaf_hash_hex) != 64:
            raise ValueError("Leaf hash must be an exact 64-character hex string (32 bytes)")
        try:
            raw = bytes.fromhex(leaf_hash_hex)
        except ValueError as exc:
            raise ValueError("Leaf hash contains non-hexadecimal characters") from exc
        if len(raw) != 32:
            raise ValueError("Decoded leaf digest must be exactly 32 bytes")
        return raw
    def append(self, leaf_hash_hex: str) -> str:
        raw_digest = self._validate_digest_hex(leaf_hash_hex)
        node = hashlib.sha256(self.LEAF_PREFIX + raw_digest).digest()
        idx = self.count
        level = 0
        while (idx >> level) & 1:
            left = self.frontier[level]
            node = hashlib.sha256(self.NODE_PREFIX + left + node).digest()
            level += 1
        if level == len(self.frontier):
            self.frontier.append(node)
        else:
            self.frontier[level] = node
        self.count += 1
        return self.root()
    def root(self) -> str:
        if self.count == 0:
            return hashlib.sha256(b"").hexdigest()
        acc = None
        for level, node in enumerate(self.frontier):
            if (self.count >> level) & 1:
                acc = node if acc is None else hashlib.sha256(self.NODE_PREFIX + node + acc).digest()
        return acc.hex()
    def to_checkpoint(self) -> Dict[str, Any]:
        # Canonical form: frontier slots whose level bit is not set in count
        # are stale (overwritten before ever being read), so emit zeros there
        # rather than historical values. This makes checkpoints comparable
        # byte-for-byte and leaves nothing unauthenticated-but-load-bearing.
        return {
            "spec": "dg-merkle-rfc6962-frontier-v1",
            "count": self.count,
            "frontier": [
                n.hex() if (self.count >> level) & 1 else "00" * 32
                for level, n in enumerate(self.frontier)
            ],
            "root": self.root(),
        }
    @classmethod
    def from_checkpoint(cls, state: Dict[str, Any]) -> "IncrementalMerkleLog":
        # Strict structural validation before trusting any field. In
        # particular, len(frontier) must equal count.bit_length(): root()
        # only folds levels whose bit is set in count, so without this a
        # tampered count sharing the low bits (e.g. 3 -> 99) or an extra
        # unused frontier entry would restore silently and later appends
        # would produce roots for a tree that never existed.
        # NOTE: this detects inconsistent/tampered checkpoints; it does not
        # authenticate one. An attacker who can rewrite the whole checkpoint
        # can forge a self-consistent one -- sign/MAC the checkpoint or
        # anchor its root externally if that threat is in scope.
        if not isinstance(state, dict):
            raise ValueError("Merkle checkpoint must be a dict")
        if state.get("spec") != "dg-merkle-rfc6962-frontier-v1":
            raise ValueError("Unsupported Merkle checkpoint spec")
        for field in ("count", "frontier", "root"):
            if field not in state:
                raise ValueError(f"Merkle checkpoint missing field: {field}")
        count = state["count"]
        if isinstance(count, bool) or not isinstance(count, int):
            raise ValueError("Merkle checkpoint count must be an int")
        if count < 0:
            raise ValueError("Merkle checkpoint count must be >= 0")
        frontier_hex = state["frontier"]
        if not isinstance(frontier_hex, list):
            raise ValueError("Merkle checkpoint frontier must be a list")
        if len(frontier_hex) != count.bit_length():
            raise ValueError(
                "Corrupted Merkle checkpoint: frontier length "
                f"{len(frontier_hex)} inconsistent with count {count}"
            )
        frontier = [cls._validate_digest_hex(h) for h in frontier_hex]
        # Neutralize stale slots (bit not set in count): they are overwritten
        # before being read, but zeroing them means a tampered stale value
        # cannot influence restored state under any future read pattern.
        frontier = [
            node if (count >> level) & 1 else bytes(32)
            for level, node in enumerate(frontier)
        ]
        inst = cls()
        inst.count = count
        inst.frontier = frontier
        if inst.root() != state["root"]:
            raise ValueError("Corrupted Merkle checkpoint: root mismatch")
        return inst

# --- v3.2 draft: authenticated checkpoints ---
# Closes the known v3.1 limit: a fully forged self-consistent checkpoint.
# HMAC-SHA256 over canonical JSON of the v1 checkpoint, domain-separated.
# Key management is the deployer's job (env/KMS/HSM); never store the key
# beside the checkpoint.
import hmac as _hmac
import json as _json

_CHECKPOINT_MAC_DOMAIN = b"dg-merkle-checkpoint-mac-v1\x00"

def _checkpoint_mac(state: Dict[str, Any], key: bytes) -> str:
    if not isinstance(key, (bytes, bytearray)) or len(key) < 16:
        raise ValueError("Checkpoint MAC key must be at least 16 bytes")
    body = {k: state[k] for k in ("spec", "count", "frontier", "root")}
    canonical = _json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    return _hmac.new(bytes(key), _CHECKPOINT_MAC_DOMAIN + canonical, hashlib.sha256).hexdigest()

def sign_checkpoint(state: Dict[str, Any], key: bytes) -> Dict[str, Any]:
    signed = dict(state)
    signed["mac"] = _checkpoint_mac(state, key)
    return signed

def restore_signed_checkpoint(state: Dict[str, Any], key: bytes) -> "IncrementalMerkleLog":
    if not isinstance(state, dict) or "mac" not in state:
        raise ValueError("Signed checkpoint missing MAC")
    expected = _checkpoint_mac(state, key)
    if not _hmac.compare_digest(str(state["mac"]), expected):
        raise ValueError("Checkpoint MAC verification failed: forged or tampered checkpoint")
    return IncrementalMerkleLog.from_checkpoint(state)
