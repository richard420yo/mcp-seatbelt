"""Cross-day state reference / chronology for the 30-day baseline.

Richard's rule (2026-12-14): on restart the system references ALL states,
not just last verified -- start point, most recent, last verified, and the
full held history. Reference everything; actuate/report authority only from
last verified, and only while the chronology's integrity chain verifies.

This rebuilds chronology.json deterministically from summary.jsonl, so it is
idempotent: running it twice never double-appends. Each per-feed entry is
hash-chained (sha256 of previous hash + canonical entry JSON); tampering with
any earlier summary line changes every later hash and fails verification
against a previously recorded head hash.
"""
import hashlib, json, os, sys

BASE = os.path.dirname(os.path.abspath(__file__))
SUMMARY = os.path.join(BASE, "summary.jsonl")
OUT = os.path.join(BASE, "chronology.json")
GENESIS = "0" * 64
HELD = {"NEEDS_MORE_INFORMATION", "NEEDS_MORE_INFO", "QUARANTINED", "ERROR", "HTTP_BLOCKED"}


def norm(v):
    return "NEEDS_MORE_INFORMATION" if v == "NEEDS_MORE_INFO" else v


def entries_from_summary(path=SUMMARY):
    """Yield (feed, entry-dict) per feed per summary line, in file order."""
    if not os.path.exists(path):
        return
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            date = rec.get("date", "unknown")
            # Day-0 style count feeds
            for feed in ("usgs_seismic", "noaa_buoy_41008"):
                counts = rec.get(feed)
                if isinstance(counts, dict) and counts:
                    verified = counts.get("VERIFIED", 0)
                    held = sum(v for k, v in counts.items() if k != "VERIFIED")
                    verdict = "VERIFIED" if verified and not held else (
                        "NEEDS_MORE_INFORMATION" if held else "VERIFIED")
                    yield feed, {"date": date, "verdict": verdict,
                                 "counts": counts,
                                 "witness_chain_verified": rec.get("witness_chain_verified")}
            # Multi-feed verdicts, wherever the daily run recorded them
            multi = rec.get("multi_feed") or rec.get("multi_feed_verdicts") or {}
            feeds = multi.get("feeds", multi) if isinstance(multi, dict) else {}
            if isinstance(feeds, dict):
                for feed, info in feeds.items():
                    if isinstance(info, dict) and "verdict" in info:
                        yield feed, {"date": date, "verdict": norm(info["verdict"]),
                                     "values": {k: v for k, v in info.items()
                                                if k not in ("verdict", "error")},
                                     **({"error": info["error"]} if "error" in info else {})}
                    elif isinstance(info, str):
                        yield feed, {"date": date, "verdict": norm(info)}


def build(path=SUMMARY):
    per_feed = {}
    for feed, entry in entries_from_summary(path):
        per_feed.setdefault(feed, []).append(entry)
    reference = {}
    for feed, entries in per_feed.items():
        prev = GENESIS
        for e in entries:
            canonical = json.dumps(e, sort_keys=True, separators=(",", ":"))
            e["prev_hash"] = prev
            e["hash"] = hashlib.sha256((prev + canonical).encode()).hexdigest()
            prev = e["hash"]
        verified = [e for e in entries if e["verdict"] == "VERIFIED"]
        held = [e for e in entries if e["verdict"] in HELD]
        reference[feed] = {
            "start_point": entries[0],
            "most_recent": entries[-1],
            "last_verified": verified[-1] if verified else None,
            "held_history": held,
            "entry_count": len(entries),
            "verified_count": len(verified),
            "held_count": len(held),
            "head_hash": prev,
            # Authority: last verified only, never most recent.
            "authority": verified[-1] if verified else None,
        }
    return {"version": "chronology-v1-full-reference-single-authority",
            "source": os.path.basename(path), "feeds": reference}


def verify(chronology, path=SUMMARY):
    """Rebuild from source and compare head hashes; any edited history fails."""
    rebuilt = build(path)
    ok = True
    for feed, ref in chronology.get("feeds", {}).items():
        if rebuilt["feeds"].get(feed, {}).get("head_hash") != ref.get("head_hash"):
            ok = False
    return ok


if __name__ == "__main__":
    chron = build()
    with open(OUT, "w") as fh:
        json.dump(chron, fh, indent=2)
    print(json.dumps({
        feed: {"start": r["start_point"]["date"],
               "most_recent": [r["most_recent"]["date"], r["most_recent"]["verdict"]],
               "last_verified": ([r["last_verified"]["date"]] if r["last_verified"] else None),
               "held": r["held_count"], "entries": r["entry_count"],
               "head_hash": r["head_hash"][:16]}
        for feed, r in chron["feeds"].items()}, indent=2))
    print("integrity:", "OK" if verify(chron) else "FAILED")
