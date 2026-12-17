# Public versus proprietary boundary
Public/open-core in this bundle: frozen v3.1 kernel and tests, safety-core
synthetic model, chronology and public-feed ingest, fixture checker, docs.
Not included, proprietary: DATA-Guard policy/HMAC engine internals beyond this
bundle, TQGM/fingerprint kernels, hallucination gate, multi-physics conservation
equations, topological compression, Ed25519 licensing worker. Public bundle
signing is HMAC-SHA256 in-memory; Ed25519 + external KMS/HSM is private/extended.
No secrets, license keys, or personal data are included. pii_present_flag == 0.
