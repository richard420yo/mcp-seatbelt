# mcp-seatbelt

<!-- mcp-name: io.github.richard420yo/mcp-seatbelt -->

Deterministic guardrails for AI agents and MCP tool execution.
Replace the watcher model with physical laws.

Decoded Space (Python) mcp-seatbelt -- a deterministic gate library
plus a thin stdio MCP server wrapper. Not affiliated with other
projects of the same name.

[![richard420yo/mcp-seatbelt MCP server](https://glama.ai/mcp/servers/richard420yo/mcp-seatbelt/badges/score.svg)](https://glama.ai/mcp/servers/richard420yo/mcp-seatbelt)

Start point, most recent point, last verified. When something is wrong,
the system shows it and holds — `NEEDS_MORE_INFORMATION` — instead of
guessing or actuating.

## Quickstart

Install first (under 5 minutes):

```bash
pip install mcp-seatbelt
```

PyPI 0.3.6 includes the library, chronology receipts (below), and
the thin stdio MCP server wrapper (`mcp-seatbelt-server`).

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

## Chronology receipts

Every gated action can leave a hash-chained receipt: what was
attempted, by whom, what the gate decided, in what order. The payload
is hashed, never stored (`pii_present_flag` 0). Editing or reordering
history breaks verification; tamper loses last-verified authority
while the entries stay referenced.

```python
from mcp_seatbelt import ChronologyReceipts

receipts = ChronologyReceipts()
receipts.append("transfer", "agent", {"amount": 100}, verified=True)
receipts.append("transfer", "agent", {"amount": 25000},
                decision="HELD", reason="over_limit")
receipts.verify()                            # True
receipts.states()["last_verified"]["seq"]    # 0 -- held is referenced,
                                             # never authority
```

In-memory, single-process. A hash chain is tamper-evident relative to
a trusted head hash (`receipts.head`); anchor the head externally
(timestamping, WORM, signing) for real audit. Receipts prove record
integrity and order, not that an action was wise.

## MCP server (stdio, demo tools)

```bash
pip install mcp-seatbelt
mcp-seatbelt-server        # or: python -m mcp_seatbelt.server
```

MCP client config example:

```json
{"mcpServers": {"mcp-seatbelt": {"command": "mcp-seatbelt-server"}}}
```

Tools: `transfer_demo` (gated demo, no real money -- per-call limit
10000, per-window 10 calls / 5000 total per 60s, invalid or
retry-storm calls return HELD and do not execute) and
`seatbelt_status`. In-memory, single-process. This wrapper shows
the gate in front of tool execution; wire your own tools behind
`data_guard` in the library for real use.

## Proof

- Kernel test suite: 70/70 checks (`python3 -m pytest tests/` or run the test file)
- MCP server wrapper: 4/4 checks (initialize, tools/list, gated HELD, stdio subprocess)
- WindowBound: 10/10 checks (retry storm, sliding window, held calls
  not consuming the window, clock regression held)
- ChronologyReceipts: 11/11 checks (chain/states, payload hashed not
  stored, tamper and reorder break verification, held never authority,
  timestamp regression rejected)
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

## License verification (offline)

Decoded Space licenses are Ed25519-signed and can be verified offline,
with no network call. Public key (DER SubjectPublicKeyInfo, base64):

```text
MCowBQYDK2VwAyEAaEmEEG6uCv39GNOx/qg1/epG1LiNv18eMpWuwmQ9asA=
```

To verify a license key:

1. Base64-decode the license key and parse the JSON.
2. Remove the `signature` field; base64-decode its value.
3. Re-encode the remaining fields as compact JSON — separators `,` and
   `:`, field order as issued (do **not** sort keys).
4. Verify the Ed25519 signature over those UTF-8 bytes with the public
   key above.

```python
import base64, json
from cryptography.hazmat.primitives import serialization

PUBLIC_KEY_B64 = "MCowBQYDK2VwAyEAaEmEEG6uCv39GNOx/qg1/epG1LiNv18eMpWuwmQ9asA="

def verify_license(license_key: str) -> dict:
    payload = json.loads(base64.b64decode(license_key))
    signature = base64.b64decode(payload.pop("signature"))
    message = json.dumps(payload, separators=(",", ":")).encode()
    public_key = serialization.load_der_public_key(
        base64.b64decode(PUBLIC_KEY_B64)
    )
    public_key.verify(signature, message)  # raises if invalid
    return payload
```

A valid signature proves the license was issued by Decoded Space and
has not been altered. Keep your license key private; this public key
is safe to share.

## License

Dual-licensed under MIT OR Apache-2.0, at your option.
Copyright Decoded Space LLC.

decodedspace.io — #TrueTech

Status: v3.2 preview. v3.1 remains frozen on Zenodo.
