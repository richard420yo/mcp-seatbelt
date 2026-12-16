# mcp-seatbelt

Deterministic guardrails for AI agents and MCP tool execution.
Replace the watcher model with physical laws.

Start point, most recent point, last verified. When something is wrong,
the system shows it and holds — `NEEDS_MORE_INFORMATION` — instead of
guessing or actuating.

## Quickstart

Install first:

```bash
pip install git+https://github.com/richard420yo/mcp-seatbelt
```
 (under 5 minutes)

```python
from mcp_seatbelt import WindowBound, data_guard

# Both bounds: per-call stops one oversized action, per-window stops
# retry storms. Concentration in space, and concentration in time.
window = WindowBound(max_calls=10, max_total=5000, window_seconds=60)

def policy(name, canonical, flattened):
    for k, v in flattened.items():
        if k.split('.')[-1].lower().startswith("amount") and isinstance(v, (int, float)) and v > 10000:
            return {"status": "HELD", "reason": "over_limit"}
    return window(name, canonical, flattened)

@data_guard(policy, on_block="hold")
def transfer(amount):
    return f"sent {amount}"

transfer(100)      # sent 100
transfer(25000)    # HELD: over_limit (per-call; window untouched)
transfer("25000")  # HELD: validation_failed
# Ten retries of 600: each legal alone, held once the window total
# would pass 5000 -- HELD: window_total_limit
```

`WindowBound` counts only allowed calls (a held call exposed nothing),
bounds each tool separately, and fails closed on a missing quantity or
a clock moving backwards. It is in-memory and single-process; a
multi-process deployment needs a shared store behind the same check.

Recursive validation runs by default before policy, fail closed:
string, negative, NaN, infinite and boolean amounts are held even
with a simple policy. Bare `*args` are rejected unless explicitly
allowed with a policy that inspects them.

## Proof

- Kernel test suite: 70/70 checks (`python3 -m pytest tests/` or run the test file)
- WindowBound: 10/10 checks (retry storm, sliding window, held calls
  not consuming the window, clock regression held)
- Adversarial fuzz: 26/26 (over-limit, replay, tamper, forged checkpoint, concentration holds)
- Measured tiers (Python 3.12, test VM, in-memory, not an SLA):
  gate p50 0.0104 ms; end-to-end gate+safety+witness+Merkle p50 0.0269 ms
- Reproducibility bundle: Zenodo DOI 10.5281/zenodo.25256314 (v3.1)
- We withdrew a latency claim that did not reproduce. Honestly is our policy.

## Boundaries

Open-core: this wrapper. Proprietary: DATA-Guard policy/HMAC engine
internals beyond this bundle, TQGM (Thermodynamic Quantum Gradient
Model) kernels, hallucination gate, Ed25519 licensing worker.
Public code is HMAC-SHA256; Ed25519 + external KMS/HSM is extended.

## License

Dual-licensed under MIT OR Apache-2.0, at your option.
Copyright Decoded Space LLC.

decodedspace.io — #TrueTech

Status: v3.2 preview. v3.1 remains frozen on Zenodo.
