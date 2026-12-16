from mcp_seatbelt import WindowBound, data_guard

# Both bounds (design feedback from u/QuanTradin, r/mcp 2026-12-15):
# per-call stops one oversized action, per-window stops retry storms.
# Per-call is concentration in space, per-window is concentration in time.
window = WindowBound(max_calls=10, max_total=5000, window_seconds=60)

def policy(name, canonical, flattened):
    for k, v in flattened.items():
        if k.split('.')[-1].lower().startswith("amount") and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 10000:
            return {"status": "HELD", "reason": "over_limit"}
    return window(name, canonical, flattened)

@data_guard(policy, on_block="hold")
def transfer(amount, note="x"):
    return f"sent {amount}"

print(transfer(100))       # sent 100
print(transfer(25000))     # HELD over_limit (per-call; window untouched)
print(transfer("25000"))   # HELD validation_failed
print(transfer(-5))        # HELD validation_failed
for _ in range(10):        # retry storm: each call legal, total is not
    print(transfer(600))   # 8 sent (100 + 8*600 = 4900), then HELD window_total_limit
