# Changelog
## 0.3.2 (2026-12-16)
- Release version for PyPI packaging (not yet published to PyPI)
- README: license verification public key, pip install instructions
## Unreleased (v3.2 draft)
- WindowBound per-window exposure bound (max calls and/or max total per
  sliding window, per tool, held calls never consume the window) --
  design feedback from u/QuanTradin, r/mcp 2026-12-15: both bounds,
  window first. In-memory, single-process.
- Decorator runs recursive validation by default before policy (fuzz finding 2026-12-15)
- Authenticated HMAC-SHA256 checkpoints (draft)
- Measured benchmark tiers replace withdrawn latency claim
## v3.1 (2026-12-15, Zenodo 10.5281/zenodo.25256314)
- Hardened kernel 70/70, safety core 45/45, concentration of energy law
