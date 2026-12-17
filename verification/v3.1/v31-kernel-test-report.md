# DATA-Guard v3.1 Section 7.2 Kernel — Independent Test Run
December 14, 2026

Scope: the exact Python kernel printed in Section 7.2 of the V3.1 blueprint Richard shared, extracted verbatim (292 lines, compiles clean) and run against the original adversarial cases plus edge probes. This tests the kernel as printed, not a frozen release bundle — bundle/fixture/README alignment still needs the freeze runbook.

Original result: 46 of 49 checks passed. **Update (same day): the checkpoint issue below is patched and regression-tested; the suite is now 66 of 67, with the sole remaining failure being the documented bare `*args` limitation.** See "Patch applied" at the end.

## Failures / claim corrections

1. **Merkle checkpoint recovery accepts a tampered count. — FIXED, see patch section.** Changing a count=3 checkpoint to count=99 was accepted and the root still matched, because `root()` only folds frontier levels whose bit is set in `count`, and 3 and 99 share the low two bits. Appending after restore then produced a root for a tree that never existed. Same for an extra unused frontier entry: accepted silently.
2. **Unnamed `*args` values are visible but not semantically named. — STILL OPEN, design decision needed.** `transfer(25000)` on a named parameter is held, and `**kwargs` amount is held (`kwargs.amount`). But a bare `*args` value arrives as `args[0]`, so an amount-based policy cannot know it is an amount. The blueprint line "nested positional/keyword args enforce identical policy rules" is true for named/nested parameters, overstated for unnamed varargs. Either document that policies must handle `args[i]`, or reject/warn on guarded functions with bare `*args`. This is the one remaining red check in the suite, kept red deliberately until the semantics are decided.

## What passed

- Guard: positional and keyword over-limit held; nominal allowed; raise mode raises `PermissionError`; async held/allowed correctly; nested dict/list amounts held; empty policy decision fails closed.
- Validation: string amount, negative amount, `Amount`, `amount_usd`, nested NaN, set NaN, Decimal NaN/negative, bool amount, Inf all rejected; cyclic dict fails closed; schema missing-field and bool-for-numeric rejected. Note: schema `(int, float)` rejects Decimal amounts — decide if that is intended, since `validate_payload` accepts finite Decimals.
- Witness: valid chain verifies; tampering with triage, `event_type`, or `metadata` all detected; tail truncation detected with `expected_count`; tip-anchor mismatch detected. Without an external count/tip anchor, a truncated chain still verifies — expected, but the public claim must keep the anchor condition attached. Non-JSON metadata (Decimal) raises `TypeError` instead of returning `(False, reason)` — fail-closed, but inconsistent API.
- Buoys: paired stations verify; single-station fails; 23/25 sparse fails (8% coverage); paired stations pass through a 30 hPa temporal drift; spatial divergence fails; duplicate same-station records do not fake a second station.
- Merkle: locked vectors for counts 0–5 reproduce exactly; `abcd`, empty, and non-hex leaves rejected; checkpoint round-trip exact. Uppercase hex leaves are accepted (normalized by `bytes.fromhex`) — harmless, but note it if the spec says lowercase.

## Claim labeling for the public baseline

- Reproduced (this run): guard binding for named/nested args, recursive validation net, full-record witness hashing, paired buoy logic, Merkle vectors 0–5, checkpoint inconsistency detection (post-patch).
- Implemented, not yet bundle-verified: fixture scripts, README/site alignment, 10/10 suite as shipped in a frozen artifact.
- Fix before claiming: varargs policy semantics. Checkpoint *authentication* (sign/MAC or external root anchor) is still required before claiming resistance to an attacker who can rewrite the whole checkpoint — the patch detects inconsistent/tampered fields, it does not authenticate the checkpoint as a whole.

## Patch applied (December 14, 2026)

`IncrementalMerkleLog.from_checkpoint` in `kernel_v31.py` now validates strictly before trusting any field, raising `ValueError` on: non-dict state; wrong spec; missing `count`/`frontier`/`root`; count that is bool, float, string, or negative (previously `int()` silently coerced `"3"` and `3.0`); frontier that is not a list; and `len(frontier) != count.bit_length()` — the check that kills both the count 3→99 tamper and the extra-frontier-entry case (count=0 requires an empty frontier). Same-bit-length count changes (3→2, 5→6) are caught by the existing root comparison. Stale frontier slots (level bit not set in count) are zeroed on restore so a tampered stale value cannot influence restored state, and `to_checkpoint` now emits zeros in stale slots, making checkpoints canonical: to→from→to is byte-identical. Old checkpoints with historical stale values still restore correctly.

18 regression checks added to `test_kernel_v31.py` covering all of the above plus: tampered root, tampered active frontier entry, truncated frontier, count=0 round-trip, stale-slot tamper neutralization (subsequent append roots unchanged), canonical round-trip for counts 0–5, and restore+continue equivalence with an uninterrupted log at every split point 0–20.

**Final result: 66 of 67 checks passed.** The one failure is `*args amount held?` — the documented bare-varargs limitation above, awaiting a design decision (reject/warn on guarded bare `*args`, or document that policies must handle `args[i]`). Companion suite in `../decoded-space-v31-fixes/` still passes 10/10. Merkle vectors 0–5 unchanged by the patch.

Files: `kernel_v31.py` (Section 7.2 kernel + checkpoint patch), `test_kernel_v31.py` (67 checks, rerunnable).
