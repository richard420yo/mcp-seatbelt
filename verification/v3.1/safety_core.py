"""Executable mirror of the Decoded Space hardware safety core.
Theoretically functioning model: same logic as safety_core.rs, runnable
without silicon. Tags: SYNTHETIC_SIMULATION_DATA. No bench claims."""
import hashlib, hmac, math, struct, zlib

# --- P0 fix 1: quorum bounds (ACTIVE 16 vs TOTAL 32 out-of-bounds) ---
TOTAL_RACK_NODES = 32
def evaluate_quorum(votes, active_nodes):
    """votes: list[bool] length TOTAL_RACK_NODES. Only first active_nodes count.
    Fail-closed on any inconsistency."""
    if not isinstance(active_nodes, int) or isinstance(active_nodes, bool): return False
    if active_nodes <= 0 or active_nodes > TOTAL_RACK_NODES: return False
    if len(votes) != TOTAL_RACK_NODES: return False
    yes = sum(1 for i in range(active_nodes) if votes[i] is True)
    f = (active_nodes - 1) // 3
    return yes >= 2 * f + 1

# --- P0 fix 2: signature verification fail-closed (was stubbed true) ---
# Model uses HMAC-SHA256 as the authenticated-frame primitive; on silicon
# this slot is Ed25519 verify. Interface identical: any doubt -> False.
def verify_frame_auth(frame: bytes, tag: bytes, key: bytes) -> bool:
    if not key or len(key) < 16 or len(tag) != 32: return False
    expected = hmac.new(key, b"dg-frame-auth-v1\x00" + frame, hashlib.sha256).digest()
    return hmac.compare_digest(tag, expected)

def sign_frame(frame: bytes, key: bytes) -> bytes:
    return hmac.new(key, b"dg-frame-auth-v1\x00" + frame, hashlib.sha256).digest()

# --- Framing: 0xA5 0x5A + len + payload + CRC32, resync, bounded retries ---
def encode_frame(payload: bytes) -> bytes:
    return b"\xa5\x5a" + struct.pack(">H", len(payload)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xffffffff)

class FrameParser:
    def __init__(self, max_payload=512):
        self.buf = bytearray(); self.max_payload = max_payload; self.rejected = 0
    def feed(self, data: bytes):
        """Returns list of verified payloads. Corrupt frames dropped, resync on header."""
        self.buf += data; out = []
        while True:
            i = self.buf.find(b"\xa5\x5a")
            if i < 0:
                self.buf = self.buf[-1:] if self.buf.endswith(b"\xa5") else bytearray(); break
            if i > 0: del self.buf[:i]
            if len(self.buf) < 4: break
            ln = struct.unpack(">H", self.buf[2:4])[0]
            if ln > self.max_payload:
                self.rejected += 1; del self.buf[:2]; continue
            if len(self.buf) < 4 + ln + 4: break
            payload = bytes(self.buf[4:4+ln])
            crc = struct.unpack(">I", self.buf[4+ln:8+ln])[0]
            del self.buf[:8+ln]
            if zlib.crc32(payload) & 0xffffffff == crc: out.append(payload)
            else: self.rejected += 1
        return out

# --- Rolling O(1) Welford, 64-sample window semantics (count/mean/M2) ---
class Welford:
    def __init__(self): self.n=0; self.mean=0.0; self.m2=0.0
    def push(self, x):
        if not isinstance(x,(int,float)) or isinstance(x,bool) or not math.isfinite(x): return False
        self.n += 1; d = x - self.mean; self.mean += d / self.n; self.m2 += d * (x - self.mean); return True
    @property
    def variance(self): return self.m2 / self.n if self.n else 0.0

# --- Discrete-time CBF safe-hold: h(x)>=0 permits, else hold ---
class SafetyGate:
    def __init__(self, max_blade_mv, max_temp_c, stale_limit_ticks):
        self.max_blade_mv=max_blade_mv; self.max_temp_c=max_temp_c
        self.stale_limit=stale_limit_ticks; self.last_tick=None; self.seq_seen=set()
    def evaluate(self, *, tick, seq, blade_mv, temp_c, corroborated, pii_flag):
        """Returns (charge_permitted, reason). Fail-closed on every doubt."""
        if pii_flag != 0: return False, "PII_FLAG"
        if seq in self.seq_seen: return False, "REPLAY"
        for v in (blade_mv, temp_c):
            if not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v):
                return False, "NON_FINITE"
        if self.last_tick is not None and tick - self.last_tick > self.stale_limit:
            return False, "STALE"
        if not corroborated: return False, "NEEDS_MORE_INFORMATION"
        h = min(self.max_blade_mv - blade_mv, (self.max_temp_c - temp_c) * 100.0)
        if h < 0: return False, "CBF_BREACH"
        self.seq_seen.add(seq); self.last_tick = tick
        return True, "VERIFIED"

# --- Dual-bank Last Cleared / Most Recent ---
class DualBank:
    def __init__(self, key): self.key=key; self.cleared=None; self.recent=None
    def _mac(self, state): return hmac.new(self.key, b"dg-bank-v1\x00"+repr(sorted(state.items())).encode(), hashlib.sha256).hexdigest()
    def commit_recent(self, state): self.recent = (dict(state), self._mac(state))
    def promote_to_cleared(self):
        if self.recent and hmac.compare_digest(self.recent[1], self._mac(self.recent[0])):
            self.cleared = self.recent; return True
        return False
    def resume(self):
        """Resume from Last Cleared only; Most Recent never actuates unverified."""
        if self.cleared and hmac.compare_digest(self.cleared[1], self._mac(self.cleared[0])):
            return dict(self.cleared[0])
        return None

# --- Law: time honesty (no shared perfect now) ---
class ClockInterval:
    """A timestamp is an interval [t_min, t_max], never false precision.
    Drift budget widens the interval; corroboration requires overlap."""
    def __init__(self, t_center, drift_ppm, since_sync_s):
        if not math.isfinite(t_center) or drift_ppm < 0 or since_sync_s < 0:
            raise ValueError("invalid clock interval inputs")
        half = drift_ppm * 1e-6 * since_sync_s
        self.t_min = t_center - half; self.t_max = t_center + half
    def overlaps(self, other): return self.t_min <= other.t_max and other.t_min <= self.t_max
    def definitely_before(self, other): return self.t_max < other.t_min

# --- Law: measurement cost (every reading has noise + latency) ---
class Measurement:
    """A reading carries value, noise sigma, and age. Gate decisions use
    value +/- k*sigma; stale readings widen uncertainty instead of
    pretending to be current truth."""
    def __init__(self, value, sigma, age_s, max_age_s):
        for v in (value, sigma, age_s, max_age_s):
            if not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v):
                raise ValueError("non-finite measurement")
        if sigma < 0 or age_s < 0 or max_age_s <= 0: raise ValueError("invalid measurement budget")
        self.value=value; self.sigma=sigma; self.age_s=age_s; self.max_age_s=max_age_s
    @property
    def stale(self): return self.age_s > self.max_age_s
    def bounds(self, k=3.0):
        widen = 1.0 + (self.age_s / self.max_age_s)
        return self.value - k*self.sigma*widen, self.value + k*self.sigma*widen
    def within_limit(self, limit, k=3.0):
        """True only if even the pessimistic bound respects the limit."""
        if self.stale: return False
        return self.bounds(k)[1] <= limit

# --- Resume with full state reference (Richard, 2026-12-14) ---
# On restart the system references ALL states: start point, most recent,
# last verified, and the held/quarantined history. It ACTUATES only from
# last verified. Reference is memory; authority is last verified.
class StateHistory:
    def __init__(self, key):
        self.key=key; self.start=None; self.recent=None
        self.cleared=None; self.held=[]
    def _mac(self, state):
        return hmac.new(self.key, b"dg-state-v1\x00"+repr(sorted(state.items())).encode(), hashlib.sha256).hexdigest()
    def record_start(self, state):
        if self.start is None: self.start=(dict(state), self._mac(state))
    def record_recent(self, state): self.recent=(dict(state), self._mac(state))
    def record_held(self, state, reason): self.held.append((dict(state), reason, self._mac(state)))
    def promote_cleared(self, state): self.cleared=(dict(state), self._mac(state))
    def _valid(self, entry): return entry is not None and hmac.compare_digest(entry[1] if len(entry)==2 else entry[2], self._mac(entry[0]))
    def resume_reference(self):
        """Returns every state for reference, each with integrity status.
        Only last_verified carries actuation authority."""
        def view(entry):
            if entry is None: return None
            return {"state": dict(entry[0]), "integrity": "VERIFIED" if self._valid(entry) else "TAMPERED"}
        return {
            "start_point": view(self.start),
            "most_recent": view(self.recent),
            "last_verified": view(self.cleared),
            "held_history": [{"state": dict(s), "reason": r,
                              "integrity": "VERIFIED" if self._valid((s,r,m)) else "TAMPERED"}
                             for s,r,m in self.held],
            "actuation_authority": "last_verified" if self._valid(self.cleared) else None,
        }

# --- Law: concentration of energy (Richard, 2026-12-15) ---
# Beside conservation: totals accounted is not enough. Where energy
# concentrates (density, gradient, rate of concentration) decides danger:
# thermal runaway, charge density, hotspots, gravity wells. TQGM gradient
# thinking: concentration differences drive flow and decay.
class EnergyConcentration:
    """Bounds local energy density, gradient vs neighbours, and rate of
    concentration change. All thresholds NEEDS_FURTHER_INFORMATION until
    bench characterization; synthetic model only."""
    def __init__(self, max_density, max_gradient, max_rate_per_s):
        for v in (max_density, max_gradient, max_rate_per_s):
            if not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) or v <= 0:
                raise ValueError("invalid concentration budget")
        self.max_density=max_density; self.max_gradient=max_gradient
        self.max_rate=max_rate_per_s; self._last=None  # (density, t)
    def evaluate(self, *, density, neighbour_density, t):
        """Returns (permitted, reason). Fail-closed on every doubt."""
        for v in (density, neighbour_density, t):
            if not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v):
                return False, "NON_FINITE"
        if density < 0 or neighbour_density < 0:
            return False, "NEGATIVE_DENSITY"
        if density > self.max_density:
            return False, "CONCENTRATION_LIMIT"
        if abs(density - neighbour_density) > self.max_gradient:
            return False, "GRADIENT_LIMIT"
        if self._last is not None:
            last_density, last_t = self._last
            dt = t - last_t
            if dt <= 0:
                return False, "TIME_NOT_MONOTONIC"
            if (density - last_density) / dt > self.max_rate:
                return False, "CONCENTRATION_RATE"
        self._last = (density, t)
        return True, "VERIFIED"
